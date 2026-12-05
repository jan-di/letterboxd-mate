"""Workspaces and their members, see docs/spec/workspace.md. Callers own the transaction."""

import uuid
from enum import StrEnum

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import User, Workspace, WorkspaceMember
from .auth import InvalidUsername, normalize_username


class Role(StrEnum):
    MANAGER = "manager"
    VIEWER = "viewer"


class WorkspaceError(Exception):
    """Base class; the message is safe to show to users."""


class NotFound(WorkspaceError):
    pass


class Forbidden(WorkspaceError):
    pass


class InvalidName(WorkspaceError):
    pass


class UnknownUser(WorkspaceError):
    pass


class AlreadyMember(WorkspaceError):
    pass


class LastManager(WorkspaceError):
    pass


def normalize_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise InvalidName("Name must be 1-80 characters.")
    return name


# --- workspaces ------------------------------------------------------------------------


async def create_workspace(db: AsyncSession, creator: User, name: str) -> Workspace:
    """Create a workspace; the creator becomes its first manager."""
    workspace = Workspace(name=normalize_name(name))
    db.add(workspace)
    await db.flush()
    db.add(WorkspaceMember(workspace_id=workspace.id, user_id=creator.id, role=Role.MANAGER))
    await db.flush()
    return workspace


async def list_for_user(db: AsyncSession, user: User) -> list[tuple[Workspace, Role]]:
    rows = await db.execute(
        select(Workspace, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
        .where(WorkspaceMember.user_id == user.id)
        .order_by(Workspace.created_at, Workspace.id)
    )
    return [(w, Role(r)) for w, r in rows]


async def get_with_role(
    db: AsyncSession, workspace_id: uuid.UUID, user: User
) -> tuple[Workspace, Role]:
    """The workspace and the user's role in it. Non-members get NotFound (existence is hidden)."""
    row = (
        await db.execute(
            select(Workspace, WorkspaceMember.role)
            .join(WorkspaceMember, WorkspaceMember.workspace_id == Workspace.id)
            .where(Workspace.id == workspace_id, WorkspaceMember.user_id == user.id)
        )
    ).first()
    if row is None:
        raise NotFound("Workspace not found.")
    return row[0], Role(row[1])


async def rename_workspace(db: AsyncSession, workspace: Workspace, name: str) -> None:
    workspace.name = normalize_name(name)
    await db.flush()


async def delete_workspace(db: AsyncSession, workspace: Workspace) -> None:
    """Deletes the workspace and, via cascades, everything it owns."""
    await db.execute(delete(Workspace).where(Workspace.id == workspace.id))


# --- members ---------------------------------------------------------------------------


async def list_members(db: AsyncSession, workspace: Workspace) -> list[tuple[User, Role]]:
    rows = await db.execute(
        select(User, WorkspaceMember.role)
        .join(WorkspaceMember, WorkspaceMember.user_id == User.id)
        .where(WorkspaceMember.workspace_id == workspace.id)
        .order_by(WorkspaceMember.created_at, User.username)
    )
    return [(u, Role(r)) for u, r in rows]


async def _lock(db: AsyncSession, workspace: Workspace) -> None:
    """Serialise member changes per workspace so the last-manager rule can't be raced."""
    await db.execute(select(Workspace.id).where(Workspace.id == workspace.id).with_for_update())


async def _get_member(db: AsyncSession, workspace: Workspace, user_id: uuid.UUID):
    member = await db.get(WorkspaceMember, (workspace.id, user_id))
    if member is None:
        raise NotFound("Member not found.")
    return member


async def _other_managers(db: AsyncSession, workspace: Workspace, user_id: uuid.UUID) -> int:
    return await db.scalar(
        select(func.count()).where(
            WorkspaceMember.workspace_id == workspace.id,
            WorkspaceMember.role == Role.MANAGER,
            WorkspaceMember.user_id != user_id,
        )
    )


async def add_member(db: AsyncSession, workspace: Workspace, username: str, role: Role) -> User:
    await _lock(db, workspace)
    try:
        name = normalize_username(username)
    except InvalidUsername:
        raise UnknownUser("No such user.") from None
    user = await db.scalar(select(User).where(User.username == name, User.is_active.is_(True)))
    if user is None:
        raise UnknownUser("No such user.")
    if await db.get(WorkspaceMember, (workspace.id, user.id)) is not None:
        raise AlreadyMember("User is already a member.")
    db.add(WorkspaceMember(workspace_id=workspace.id, user_id=user.id, role=role))
    await db.flush()
    return user


async def set_role(db: AsyncSession, workspace: Workspace, user_id: uuid.UUID, role: Role) -> None:
    await _lock(db, workspace)
    member = await _get_member(db, workspace, user_id)
    if (
        member.role == Role.MANAGER
        and role != Role.MANAGER
        and not await _other_managers(db, workspace, user_id)
    ):
        raise LastManager("A workspace needs at least one manager.")
    member.role = role
    await db.flush()


async def remove_member(db: AsyncSession, workspace: Workspace, user_id: uuid.UUID) -> None:
    await _lock(db, workspace)
    member = await _get_member(db, workspace, user_id)
    if member.role == Role.MANAGER and not await _other_managers(db, workspace, user_id):
        raise LastManager("A workspace needs at least one manager.")
    await db.delete(member)
    await db.flush()
