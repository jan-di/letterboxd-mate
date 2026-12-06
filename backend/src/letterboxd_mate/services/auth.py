"""Users, sessions and invites. Callers own the transaction (commit)."""

import asyncio
import re
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..models import Invite, Session, User, UserIdentity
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


class WrongPassword(AuthError):
    pass


class LastLoginMethod(AuthError):
    pass


class IdentityTaken(AuthError):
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
    db: AsyncSession, username: str, password: str | None, *, is_admin: bool = False
) -> User:
    """`password` is None for users who log in through OIDC only."""
    name = normalize_username(username)
    if password is not None:
        check_password(password)
    user = User(
        username=name,
        password_hash=await _hash(password) if password is not None else None,
        is_admin=is_admin,
    )
    db.add(user)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise UsernameTaken("That username is already taken.") from None
    return user


async def set_password(
    db: AsyncSession, user: User, password: str, *, keep_token: str | None = None
) -> None:
    check_password(password)
    user.password_hash = await _hash(password)
    # Changing a password signs the user out everywhere (except the session making the change).
    stmt = delete(Session).where(Session.user_id == user.id)
    if keep_token:
        stmt = stmt.where(Session.token_hash != hash_token(keep_token))
    await db.execute(stmt)


async def change_password(
    db: AsyncSession, user: User, current: str | None, new: str, *, keep_token: str | None
) -> None:
    """Profile page: a user who has a password must prove they know it."""
    if user.password_hash is not None:
        ok = await asyncio.to_thread(verify_password, user.password_hash, current or "")
        if not ok:
            raise WrongPassword("The current password is wrong.")
    await set_password(db, user, new, keep_token=keep_token)


# --- identities (OIDC connections) ------------------------------------------------------


async def list_identities(db: AsyncSession, user: User) -> list[UserIdentity]:
    return list(
        (
            await db.scalars(
                select(UserIdentity)
                .where(UserIdentity.user_id == user.id)
                .order_by(UserIdentity.created_at)
            )
        ).all()
    )


async def get_user_by_identity(db: AsyncSession, issuer: str, subject: str) -> User | None:
    return await db.scalar(
        select(User)
        .join(UserIdentity, UserIdentity.user_id == User.id)
        .where(UserIdentity.issuer == issuer, UserIdentity.subject == subject)
    )


async def add_identity(db: AsyncSession, user: User, issuer: str, subject: str) -> UserIdentity:
    identity = UserIdentity(user_id=user.id, issuer=issuer, subject=subject)
    db.add(identity)
    try:
        await db.flush()
    except IntegrityError:
        await db.rollback()
        raise IdentityTaken("This account is already connected to a user.") from None
    return identity


def usable_methods(user: User, identity_count: int, settings: Settings) -> int:
    """How many ways to log in the user has right now (a disabled method does not count)."""
    password = 1 if user.password_hash and settings.password_login else 0
    return password + (identity_count if settings.oidc_enabled else 0)


async def remove_identity(
    db: AsyncSession, user: User, identity_id: uuid.UUID, settings: Settings
) -> bool:
    identities = await list_identities(db, user)
    target = next((i for i in identities if i.id == identity_id), None)
    if target is None:
        return False
    if usable_methods(user, len(identities) - 1, settings) < 1:
        raise LastLoginMethod("This is your only way to log in. Set a password first.")
    await db.delete(target)
    await db.flush()
    return True


async def suggest_username(db: AsyncSession, claims: dict) -> str:
    """A free username for a user registering through OIDC, derived from the provider's claims."""
    raw = str(claims.get("preferred_username") or str(claims.get("email") or "").split("@")[0])
    base = re.sub(r"[^a-z0-9_.-]+", "-", raw.strip().lower()).strip("-_.")[:28] or "user"
    candidate, n = base, 1
    while len(candidate) < 3 or await get_user_by_name(db, candidate) is not None:
        n += 1
        candidate = f"{base}{n}"
    return candidate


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


async def create_invite(
    db: AsyncSession, ttl: timedelta, note: str | None = None, *, is_admin: bool = False
) -> str:
    """Returns the raw token for the invite link. Redeeming it makes the user an admin if asked."""
    token = new_token()
    db.add(
        Invite(token_hash=hash_token(token), note=note, is_admin=is_admin, expires_at=_now() + ttl)
    )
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
    claimed, is_admin = await _claim_invite(db, Invite.token_hash == hash_token(token))
    # If the username is taken, create_user rolls back, which also releases the invite claim.
    user = await create_user(db, name, password, is_admin=is_admin)
    await db.execute(update(Invite).where(Invite.id == claimed).values(used_by=user.id))
    return user


async def redeem_invite_oidc(
    db: AsyncSession, invite_id: uuid.UUID, issuer: str, subject: str, claims: dict
) -> User:
    """Register through OIDC: creates a user without password, bound to the identity."""
    claimed, is_admin = await _claim_invite(db, Invite.id == invite_id)
    user = await create_user(db, await suggest_username(db, claims), None, is_admin=is_admin)
    await add_identity(db, user, issuer, subject)  # on failure this rolls back the claim, too
    await db.execute(update(Invite).where(Invite.id == claimed).values(used_by=user.id))
    return user


async def register_oidc(
    db: AsyncSession, issuer: str, subject: str, claims: dict, *, is_admin: bool = False
) -> User:
    """Open registration (MATE_OIDC_REGISTRATION): a new user without password for an identity."""
    user = await create_user(db, await suggest_username(db, claims), None, is_admin=is_admin)
    await add_identity(db, user, issuer, subject)
    return user


def oidc_admin_match(settings: Settings, claims: dict) -> bool | None:
    """Does the ID token grant admin? None: no mapping configured.

    The configured claim may be a string or a list of strings (groups, roles, entitlements).
    """
    if not (settings.oidc_admin_claim and settings.oidc_admin_value):
        return None
    value = claims.get(settings.oidc_admin_claim)
    values = value if isinstance(value, list) else [value]
    return settings.oidc_admin_value in values


def apply_oidc_admin(user: User, settings: Settings, claims: dict, *, grant_only: bool) -> None:
    """Sync the admin flag from the provider. Revokes only at login (`grant_only=False`)."""
    match = oidc_admin_match(settings, claims)
    if match is None or (not match and grant_only):
        return
    user.is_admin = match


async def _claim_invite(db: AsyncSession, match) -> tuple[uuid.UUID, bool]:
    # Claim the invite atomically so two concurrent redemptions can't both succeed.
    claimed = (
        await db.execute(
            update(Invite)
            .where(match, Invite.used_at.is_(None), Invite.expires_at > _now())
            .values(used_at=func.now())
            .returning(Invite.id, Invite.is_admin)
        )
    ).first()
    if claimed is None:
        raise InvalidInvite("This invite is invalid, expired or already used.")
    return claimed.id, claimed.is_admin


async def list_users(db: AsyncSession) -> list[User]:
    return list((await db.scalars(select(User).order_by(User.created_at))).all())


async def list_invites(db: AsyncSession) -> list[Invite]:
    return list((await db.scalars(select(Invite).order_by(Invite.created_at.desc()))).all())


async def revoke_invite(db: AsyncSession, invite_id: uuid.UUID) -> bool:
    res = await db.execute(delete(Invite).where(Invite.id == invite_id, Invite.used_at.is_(None)))
    return res.rowcount > 0
