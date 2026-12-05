"""Letterboxd users of a workspace, see docs/spec/letterboxd-users.md and caching.md.

Callers own the transaction.
"""

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..letterboxd import LetterboxdClient, LetterboxdError, MemberSummary
from ..letterboxd import NotFound as LetterboxdNotFound
from ..models import (
    Action,
    ActionLetterboxdUser,
    ChannelLetterboxdUser,
    LetterboxdUser,
    Workspace,
    WorkspaceChannel,
    WorkspaceLetterboxdUser,
)

PROFILE_TTL = timedelta(days=7)
MIN_QUERY_LENGTH = 2

_LID = re.compile(r"[A-Za-z0-9]{1,32}")
_SITE_HOSTS = {"letterboxd.com", "www.letterboxd.com"}


class LetterboxdUserError(Exception):
    """Base class; the message is safe to show to users."""


class InvalidInput(LetterboxdUserError):
    pass


class NotFound(LetterboxdUserError):
    pass


class AlreadyAdded(LetterboxdUserError):
    pass


def parse_profile_url(raw: str) -> tuple[str, str]:
    """('lid', <id>) for a boxd.it link, ('username', <name>) for a letterboxd.com profile."""
    raw = raw.strip()
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
    except ValueError:
        raise InvalidInput("That is not a valid URL.") from None
    segments = [s for s in parts.path.split("/") if s]
    if parts.scheme not in ("http", "https") or not segments:
        raise InvalidInput(
            "Paste a profile link like https://boxd.it/3LcTz or letterboxd.com/name."
        )
    if host == "boxd.it":
        if len(segments) != 1 or not _LID.fullmatch(segments[0]):
            raise InvalidInput("That boxd.it link is not valid.")
        return "lid", segments[0]
    if host in _SITE_HOSTS:
        return "username", segments[0]
    raise InvalidInput("Only boxd.it and letterboxd.com links are supported.")


def _now() -> datetime:
    return datetime.now(UTC)


async def _store(db: AsyncSession, member: MemberSummary) -> LetterboxdUser:
    values = {
        "id": member.id,
        "username": member.username,
        "display_name": member.display_name,
        "avatar_url": member.avatar_url,
        "fetched_at": _now(),
    }
    stmt = insert(LetterboxdUser).values(**values)
    stmt = stmt.on_conflict_do_update(
        index_elements=[LetterboxdUser.id], set_={k: v for k, v in values.items() if k != "id"}
    )
    await db.execute(stmt)
    row = await db.scalar(
        select(LetterboxdUser)
        .where(LetterboxdUser.id == member.id)
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def get_profile(
    db: AsyncSession, client: LetterboxdClient, lid: str, *, fresh: bool = False
) -> LetterboxdUser:
    """Cached profile; refetched if older than PROFILE_TTL or if `fresh` (caching.md).

    If a refetch fails and a cached copy exists, the stale copy is returned.
    """
    if not _LID.fullmatch(lid):
        raise NotFound("No such Letterboxd user.")
    cached = await db.get(LetterboxdUser, lid)
    if cached is not None and not fresh and _now() - cached.fetched_at < PROFILE_TTL:
        return cached
    try:
        member = await client.get_member(lid)
    except LetterboxdNotFound:
        raise NotFound("No such Letterboxd user.") from None
    except LetterboxdError:
        if cached is not None:
            return cached
        raise
    return await _store(db, member)


async def resolve_url(db: AsyncSession, client: LetterboxdClient, raw: str) -> LetterboxdUser:
    kind, value = parse_profile_url(raw)
    if kind == "username":
        try:
            value = await client.member_id_for_username(value)
        except LetterboxdNotFound:
            raise NotFound("No such Letterboxd user.") from None
    return await get_profile(db, client, value)


async def search(client: LetterboxdClient, query: str) -> list[MemberSummary]:
    query = query.strip()
    if len(query) < MIN_QUERY_LENGTH:
        raise InvalidInput(f"Enter at least {MIN_QUERY_LENGTH} characters.")
    return await client.search_members(query[:100])


# --- workspace links ---------------------------------------------------------------------


async def list_users(db: AsyncSession, workspace: Workspace) -> list[LetterboxdUser]:
    rows = await db.scalars(
        select(LetterboxdUser)
        .join(WorkspaceLetterboxdUser, WorkspaceLetterboxdUser.letterboxd_id == LetterboxdUser.id)
        .where(WorkspaceLetterboxdUser.workspace_id == workspace.id)
        .order_by(WorkspaceLetterboxdUser.created_at, LetterboxdUser.username)
    )
    return list(rows)


async def add_user(
    db: AsyncSession, client: LetterboxdClient, workspace: Workspace, lid: str
) -> LetterboxdUser:
    profile = await get_profile(db, client, lid)
    link = insert(WorkspaceLetterboxdUser).values(workspace_id=workspace.id, letterboxd_id=lid)
    result = await db.execute(link.on_conflict_do_nothing())
    if result.rowcount == 0:
        raise AlreadyAdded("That Letterboxd user is already in this workspace.")
    return profile


async def remove_user(db: AsyncSession, workspace: Workspace, lid: str) -> None:
    """Also removes the user from every action's selection of this workspace; a selection left
    empty stays (the action then has no users, docs/spec/actions.md)."""
    result = await db.execute(
        delete(WorkspaceLetterboxdUser).where(
            WorkspaceLetterboxdUser.workspace_id == workspace.id,
            WorkspaceLetterboxdUser.letterboxd_id == lid,
        )
    )
    if result.rowcount == 0:
        raise NotFound("That Letterboxd user is not in this workspace.")
    await db.execute(
        delete(ChannelLetterboxdUser).where(
            ChannelLetterboxdUser.letterboxd_id == lid,
            ChannelLetterboxdUser.channel_id.in_(
                select(WorkspaceChannel.id).where(WorkspaceChannel.workspace_id == workspace.id)
            ),
        )
    )
    await db.execute(
        delete(ActionLetterboxdUser).where(
            ActionLetterboxdUser.letterboxd_id == lid,
            ActionLetterboxdUser.action_id.in_(
                select(Action.id).where(Action.workspace_id == workspace.id)
            ),
        )
    )
