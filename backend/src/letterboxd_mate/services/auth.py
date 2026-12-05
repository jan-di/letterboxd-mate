"""Users, sessions and invites. Callers own the transaction (commit)."""

import asyncio
import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Invite, Session, User
from ..security import hash_password, hash_token, needs_rehash, new_token, verify_password

USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")
MIN_PASSWORD_LENGTH = 10


class AuthError(Exception):
    """Base class; the message is safe to show to users."""


class InvalidUsername(AuthError):
    pass


class WeakPassword(AuthError):
    pass


class UsernameTaken(AuthError):
    pass


class InvalidInvite(AuthError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def normalize_username(username: str) -> str:
    name = username.strip().lower()
    if not USERNAME_RE.match(name):
        raise InvalidUsername("Username must be 3-32 characters: letters, digits, '_', '.' or '-'.")
    return name


def check_password(password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise WeakPassword(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")


async def _hash(password: str) -> str:
    # Argon2 is deliberately slow; keep it off the event loop so logins can't stall the app.
    return await asyncio.to_thread(hash_password, password)


# --- users -----------------------------------------------------------------------------


async def create_user(
    db: AsyncSession, username: str, password: str, *, is_admin: bool = False
) -> User:
    name = normalize_username(username)
    check_password(password)
    user = User(username=name, password_hash=await _hash(password), is_admin=is_admin)
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise UsernameTaken("That username is already taken.") from None
    return user


async def set_password(db: AsyncSession, user: User, password: str) -> None:
    check_password(password)
    user.password_hash = await _hash(password)
    # Changing a password signs the user out everywhere.
    await db.execute(delete(Session).where(Session.user_id == user.id))


async def get_user_by_name(db: AsyncSession, username: str) -> User | None:
    return await db.scalar(select(User).where(User.username == username.strip().lower()))


async def authenticate(db: AsyncSession, username: str, password: str) -> User | None:
    user = await get_user_by_name(db, username)
    ok = await asyncio.to_thread(verify_password, user.password_hash if user else None, password)
    if not (ok and user and user.is_active):
        return None
    if needs_rehash(user.password_hash):  # upgrade old hashes transparently; the caller commits
        user.password_hash = await _hash(password)
    return user


# --- sessions --------------------------------------------------------------------------


async def create_session(db: AsyncSession, user: User, ttl: timedelta) -> str:
    """Returns the raw token to put in the cookie."""
    await db.execute(delete(Session).where(Session.expires_at < _now()))  # opportunistic purge
    token = new_token()
    db.add(Session(token_hash=hash_token(token), user_id=user.id, expires_at=_now() + ttl))
    await db.flush()
    return token


async def touch_session(db: AsyncSession, token: str, ttl: timedelta) -> bool:
    """Slide the expiry forward (at most once a day). True if the session was extended."""
    now = _now()
    res = await db.execute(
        update(Session)
        .where(
            Session.token_hash == hash_token(token),
            Session.expires_at > now,
            Session.expires_at < now + ttl - timedelta(days=1),
        )
        .values(expires_at=now + ttl)
    )
    return res.rowcount > 0


async def get_user_by_session(db: AsyncSession, token: str) -> User | None:
    return await db.scalar(
        select(User)
        .join(Session, Session.user_id == User.id)
        .where(
            Session.token_hash == hash_token(token),
            Session.expires_at > _now(),
            User.is_active.is_(True),
        )
    )


async def delete_session(db: AsyncSession, token: str) -> None:
    await db.execute(delete(Session).where(Session.token_hash == hash_token(token)))


# --- invites ---------------------------------------------------------------------------


async def create_invite(db: AsyncSession, ttl: timedelta, note: str | None = None) -> str:
    """Returns the raw token for the invite link."""
    token = new_token()
    db.add(Invite(token_hash=hash_token(token), note=note, expires_at=_now() + ttl))
    await db.flush()
    return token


async def get_valid_invite(db: AsyncSession, token: str) -> Invite | None:
    return await db.scalar(
        select(Invite).where(
            Invite.token_hash == hash_token(token),
            Invite.used_at.is_(None),
            Invite.expires_at > _now(),
        )
    )


async def redeem_invite(db: AsyncSession, token: str, username: str, password: str) -> User:
    name = normalize_username(username)
    check_password(password)

    # Claim the invite atomically so two concurrent redemptions can't both succeed.
    claimed = await db.scalar(
        update(Invite)
        .where(
            Invite.token_hash == hash_token(token),
            Invite.used_at.is_(None),
            Invite.expires_at > _now(),
        )
        .values(used_at=func.now())
        .returning(Invite.id)
    )
    if claimed is None:
        raise InvalidInvite("This invite is invalid, expired or already used.")

    # If the username is taken, create_user rolls back, which also releases the invite claim.
    user = await create_user(db, name, password)
    await db.execute(update(Invite).where(Invite.id == claimed).values(used_by=user.id))
    return user


async def list_invites(db: AsyncSession) -> list[Invite]:
    return list((await db.scalars(select(Invite).order_by(Invite.created_at.desc()))).all())


async def revoke_invite(db: AsyncSession, invite_id: uuid.UUID) -> bool:
    res = await db.execute(delete(Invite).where(Invite.id == invite_id, Invite.used_at.is_(None)))
    return res.rowcount > 0
