"""Sets and their members, see docs/spec/set.md. Callers own the transaction."""

import uuid
from enum import StrEnum

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import FilmSet, SetMember, User
from .auth import InvalidUsername, normalize_username


class Role(StrEnum):
    MANAGER = "manager"
    VIEWER = "viewer"


class SetError(Exception):
    """Base class; the message is safe to show to users."""


class NotFound(SetError):
    pass


class Forbidden(SetError):
    pass


class InvalidName(SetError):
    pass


class UnknownUser(SetError):
    pass


class AlreadyMember(SetError):
    pass


class LastManager(SetError):
    pass


def normalize_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise InvalidName("Name must be 1-80 characters.")
    return name


# --- sets ------------------------------------------------------------------------


async def create_set(db: AsyncSession, creator: User, name: str) -> FilmSet:
    """Create a set; the creator becomes its first manager."""
    set = FilmSet(name=normalize_name(name))
    db.add(set)
    await db.flush()
    db.add(SetMember(set_id=set.id, user_id=creator.id, role=Role.MANAGER))
    await db.flush()
    return set


async def list_for_user(db: AsyncSession, user: User) -> list[tuple[FilmSet, Role]]:
    rows = await db.execute(
        select(FilmSet, SetMember.role)
        .join(SetMember, SetMember.set_id == FilmSet.id)
        .where(SetMember.user_id == user.id)
        .order_by(FilmSet.created_at, FilmSet.id)
    )
    return [(w, Role(r)) for w, r in rows]


async def get_with_role(db: AsyncSession, set_id: uuid.UUID, user: User) -> tuple[FilmSet, Role]:
    """The set and the user's role in it. Non-members get NotFound (existence is hidden)."""
    row = (
        await db.execute(
            select(FilmSet, SetMember.role)
            .join(SetMember, SetMember.set_id == FilmSet.id)
            .where(FilmSet.id == set_id, SetMember.user_id == user.id)
        )
    ).first()
    if row is None:
        raise NotFound("Set not found.")
    return row[0], Role(row[1])


async def rename_set(db: AsyncSession, set: FilmSet, name: str) -> None:
    set.name = normalize_name(name)
    await db.flush()


async def delete_set(db: AsyncSession, set: FilmSet) -> None:
    """Deletes the set and, via cascades, everything it owns."""
    await db.execute(delete(FilmSet).where(FilmSet.id == set.id))


# --- members ---------------------------------------------------------------------------


async def list_members(db: AsyncSession, set: FilmSet) -> list[tuple[User, Role]]:
    rows = await db.execute(
        select(User, SetMember.role)
        .join(SetMember, SetMember.user_id == User.id)
        .where(SetMember.set_id == set.id)
        .order_by(SetMember.created_at, User.username)
    )
    return [(u, Role(r)) for u, r in rows]


async def _lock(db: AsyncSession, set: FilmSet) -> None:
    """Serialise member changes per set so the last-manager rule can't be raced."""
    await db.execute(select(FilmSet.id).where(FilmSet.id == set.id).with_for_update())


async def _get_member(db: AsyncSession, set: FilmSet, user_id: uuid.UUID):
    member = await db.get(SetMember, (set.id, user_id))
    if member is None:
        raise NotFound("Member not found.")
    return member


async def _other_managers(db: AsyncSession, set: FilmSet, user_id: uuid.UUID) -> int:
    return await db.scalar(
        select(func.count()).where(
            SetMember.set_id == set.id,
            SetMember.role == Role.MANAGER,
            SetMember.user_id != user_id,
        )
    )


async def add_member(db: AsyncSession, set: FilmSet, username: str, role: Role) -> User:
    await _lock(db, set)
    try:
        name = normalize_username(username)
    except InvalidUsername:
        raise UnknownUser("No such user.") from None
    user = await db.scalar(select(User).where(User.username == name, User.is_active.is_(True)))
    if user is None:
        raise UnknownUser("No such user.")
    if await db.get(SetMember, (set.id, user.id)) is not None:
        raise AlreadyMember("User is already a member.")
    db.add(SetMember(set_id=set.id, user_id=user.id, role=role))
    await db.flush()
    return user


async def set_role(db: AsyncSession, set: FilmSet, user_id: uuid.UUID, role: Role) -> None:
    await _lock(db, set)
    member = await _get_member(db, set, user_id)
    if (
        member.role == Role.MANAGER
        and role != Role.MANAGER
        and not await _other_managers(db, set, user_id)
    ):
        raise LastManager("A set needs at least one manager.")
    member.role = role
    await db.flush()


async def remove_member(db: AsyncSession, set: FilmSet, user_id: uuid.UUID) -> None:
    await _lock(db, set)
    member = await _get_member(db, set, user_id)
    if member.role == Role.MANAGER and not await _other_managers(db, set, user_id):
        raise LastManager("A set needs at least one manager.")
    await db.delete(member)
    await db.flush()
