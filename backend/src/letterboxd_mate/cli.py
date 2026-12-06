"""Operator CLI: `mate --help`."""

import asyncio
import getpass
from datetime import timedelta
from typing import Annotated

import typer

from . import migrate
from .config import get_settings
from .db import make_engine, make_sessionmaker
from .services import auth

app = typer.Typer(help="letterboxd-mate operator tools.", no_args_is_help=True)
user_app = typer.Typer(help="Manage users.", no_args_is_help=True)
invite_app = typer.Typer(help="Manage registration invites.", no_args_is_help=True)
db_app = typer.Typer(help="Database maintenance.", no_args_is_help=True)
app.add_typer(user_app, name="user")
app.add_typer(invite_app, name="invite")
app.add_typer(db_app, name="db")


def _run(coro_fn):
    """Run `coro_fn(db_session)` in a fresh event loop and commit afterwards."""

    async def main():
        engine = make_engine(get_settings().database_url)
        try:
            async with make_sessionmaker(engine)() as db:
                result = await coro_fn(db)
                await db.commit()
                return result
        finally:
            await engine.dispose()

    try:
        return asyncio.run(main())
    except auth.AuthError as e:
        typer.secho(str(e), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from None


def _ask_password(password: str | None) -> str:
    if password:
        return password
    first = getpass.getpass("Password: ")
    if first != getpass.getpass("Repeat password: "):
        typer.secho("Passwords do not match.", fg=typer.colors.RED, err=True)
        raise typer.Exit(1)
    return first


@db_app.command("upgrade")
def db_upgrade(revision: str = "head") -> None:
    """Apply database migrations manually (the server also does this on startup)."""
    migrate.upgrade(revision=revision)


@user_app.command("create")
def user_create(
    username: str,
    admin: Annotated[bool, typer.Option("--admin", help="Grant admin rights.")] = False,
    password: Annotated[
        str | None, typer.Option(help="Omit to be prompted (preferred; avoids shell history).")
    ] = None,
) -> None:
    """Create a user directly (e.g. the first admin)."""
    pw = _ask_password(password)
    user = _run(lambda db: auth.create_user(db, username, pw, is_admin=admin))
    typer.echo(f"Created user '{user.username}'{' (admin)' if admin else ''}.")


@user_app.command("list")
def user_list() -> None:
    """List users."""
    for name, is_admin, is_active in _run(_fetch_users):
        flags = ",".join(f for f, on in (("admin", is_admin), ("inactive", not is_active)) if on)
        typer.echo(f"{name}{'  [' + flags + ']' if flags else ''}")


async def _fetch_users(db):
    from sqlalchemy import select

    from .models import User

    res = await db.execute(
        select(User.username, User.is_admin, User.is_active).order_by(User.created_at)
    )
    return [tuple(r) for r in res.all()]


@user_app.command("set-password")
def user_set_password(
    username: str, password: Annotated[str | None, typer.Option()] = None
) -> None:
    """Set a new password; signs the user out everywhere."""
    pw = _ask_password(password)

    async def go(db):
        user = await auth.get_user_by_name(db, username)
        if user is None:
            raise auth.AuthError(f"No such user: {username}")
        await auth.set_password(db, user, pw)

    _run(go)
    typer.echo("Password updated.")


@user_app.command("set-admin")
def user_set_admin(
    username: str,
    revoke: Annotated[bool, typer.Option("--revoke", help="Remove admin rights instead.")] = False,
) -> None:
    """Grant (or with --revoke, remove) admin rights of an existing user."""

    async def go(db):
        user = await auth.get_user_by_name(db, username)
        if user is None:
            raise auth.AuthError(f"No such user: {username}")
        user.is_admin = not revoke

    _run(go)
    typer.echo(f"'{username}' is {'no longer' if revoke else 'now'} an admin.")


@invite_app.command("create")
def invite_create(
    note: Annotated[
        str | None, typer.Option(help="Who is this for? (shown in `invite list`)")
    ] = None,
    hours: Annotated[int | None, typer.Option(help="Validity; default from settings.")] = None,
    admin: Annotated[
        bool, typer.Option("--admin", help="The registered user becomes an admin.")
    ] = False,
) -> None:
    """Create a one-time registration link (for a normal user unless --admin)."""
    settings = get_settings()
    ttl = timedelta(hours=hours or settings.invite_ttl_hours)
    token = _run(lambda db: auth.create_invite(db, ttl, note, is_admin=admin))
    typer.echo(f"{settings.public_url.rstrip('/')}/register?token={token}")
    typer.echo(
        f"(valid for {int(ttl.total_seconds() // 3600)}h, single use{', admin' if admin else ''})",
        err=True,
    )


@invite_app.command("list")
def invite_list() -> None:
    """List invites and their state."""
    from datetime import UTC, datetime

    invites = _run(_fetch_invites)
    now = datetime.now(UTC)
    for i in invites:
        state = "used" if i.used_at else "expired" if i.expires_at < now else "open"
        role = "admin" if i.is_admin else "user"
        typer.echo(
            f"{i.id}  {state:8} {role:5} expires {i.expires_at:%Y-%m-%d %H:%M}  {i.note or ''}"
        )


async def _fetch_invites(db):
    return await auth.list_invites(db)


@invite_app.command("revoke")
def invite_revoke(invite_id: str) -> None:
    """Delete an unused invite by id."""
    import uuid

    ok = _run(lambda db: auth.revoke_invite(db, uuid.UUID(invite_id)))
    typer.echo("Revoked." if ok else "No open invite with that id.")


@app.command()
def serve(
    host: str = "0.0.0.0",
    port: int = 8000,
    reload: bool = False,
) -> None:
    """Run the API (and the built frontend, if MATE_STATIC_DIR is set). Migrates on startup."""
    import uvicorn

    uvicorn.run(
        "letterboxd_mate.app:create_app",
        factory=True,
        host=host,
        port=port,
        reload=reload,
        proxy_headers=True,
        forwarded_allow_ips=get_settings().forwarded_allow_ips,
    )


@app.command()
def worker(
    reload: Annotated[
        bool, typer.Option("--reload", help="Development: restart when the code changes.")
    ] = False,
    check: Annotated[
        bool, typer.Option("--check", help="Health check: exit 0 if a worker is alive, else 1.")
    ] = False,
) -> None:
    """Run the background worker (scheduler + task executor). Exactly one may run."""
    import logging

    if check:
        from .services import tasks

        _, alive = _run(tasks.worker_state)
        typer.echo("alive" if alive else "no heartbeat")
        raise typer.Exit(0 if alive else 1)

    logging.basicConfig(
        level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s"
    )
    if reload:
        _worker_with_reload()
        return

    from .worker import WorkerAlreadyRunning, run_worker

    try:
        asyncio.run(run_worker(get_settings()))
    except WorkerAlreadyRunning as e:
        typer.secho(str(e), fg=typer.colors.RED, err=True)
        raise typer.Exit(1) from None


def _worker_with_reload() -> None:
    """Run `mate worker` as a child process that is restarted whenever the package changes.

    The child gets SIGINT, finishes its current task and exits (releasing the worker lock) before
    the new one starts.
    """
    import sys
    from pathlib import Path

    from watchfiles import PythonFilter, run_process

    src = Path(__file__).parent
    typer.echo(f"Watching {src} for changes.")
    run_process(
        src,
        target=f"{sys.executable} -c 'from letterboxd_mate.cli import app; app()' worker",
        target_type="command",
        watch_filter=PythonFilter(),
        sigint_timeout=30,  # let a running task finish before the old worker is killed
    )
