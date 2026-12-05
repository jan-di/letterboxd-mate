import uuid

from fastapi import APIRouter, HTTPException, status

from ..services import workspaces
from .deps import DB, AnyMember, CurrentUser, Manager
from .schemas import (
    ERRORS,
    ErrorOut,
    MemberIn,
    MemberOut,
    MemberRoleIn,
    WorkspaceIn,
    WorkspaceOut,
)

NOT_FOUND = {404: {"model": ErrorOut, "description": "Workspace not found (or not a member)"}}
MANAGER_ONLY = {**NOT_FOUND, 403: {"model": ErrorOut, "description": "Manager role required"}}

router = APIRouter(prefix="/api/workspaces", tags=["workspaces"], responses=ERRORS)


def _out(workspace, role: workspaces.Role) -> WorkspaceOut:
    return WorkspaceOut(id=workspace.id, name=workspace.name, role=role.value)


def _member_out(user, role: workspaces.Role) -> MemberOut:
    return MemberOut(user_id=user.id, username=user.username, role=role.value)


@router.get("", response_model=list[WorkspaceOut])
async def list_workspaces(user: CurrentUser, db: DB):
    return [_out(w, r) for w, r in await workspaces.list_for_user(db, user)]


@router.post("", response_model=WorkspaceOut, status_code=status.HTTP_201_CREATED)
async def create_workspace(body: WorkspaceIn, user: CurrentUser, db: DB):
    try:
        workspace = await workspaces.create_workspace(db, user, body.name)
    except workspaces.InvalidName as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    await db.commit()
    return _out(workspace, workspaces.Role.MANAGER)


@router.get("/{workspace_id}", response_model=WorkspaceOut, responses=NOT_FOUND)
async def get_workspace(workspace_id: uuid.UUID, access: AnyMember):
    return _out(access.workspace, access.role)


@router.patch("/{workspace_id}", response_model=WorkspaceOut, responses=MANAGER_ONLY)
async def rename_workspace(workspace_id: uuid.UUID, body: WorkspaceIn, access: Manager, db: DB):
    try:
        await workspaces.rename_workspace(db, access.workspace, body.name)
    except workspaces.InvalidName as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    await db.commit()
    return _out(access.workspace, access.role)


@router.delete(
    "/{workspace_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=MANAGER_ONLY,
)
async def delete_workspace(workspace_id: uuid.UUID, access: Manager, db: DB):
    await workspaces.delete_workspace(db, access.workspace)
    await db.commit()


# --- members ---------------------------------------------------------------------------


@router.get("/{workspace_id}/members", response_model=list[MemberOut], responses=NOT_FOUND)
async def list_members(workspace_id: uuid.UUID, access: AnyMember, db: DB):
    return [_member_out(u, r) for u, r in await workspaces.list_members(db, access.workspace)]


@router.post(
    "/{workspace_id}/members",
    response_model=MemberOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        **MANAGER_ONLY,
        409: {"model": ErrorOut, "description": "Already a member"},
        422: {"model": ErrorOut, "description": "Unknown user or invalid request"},
    },
)
async def add_member(workspace_id: uuid.UUID, body: MemberIn, access: Manager, db: DB):
    try:
        user = await workspaces.add_member(
            db, access.workspace, body.username, workspaces.Role(body.role)
        )
    except workspaces.AlreadyMember as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    except workspaces.UnknownUser as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    await db.commit()
    return _member_out(user, workspaces.Role(body.role))


@router.patch(
    "/{workspace_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        **MANAGER_ONLY,
        409: {"model": ErrorOut, "description": "Would remove last manager"},
    },
)
async def change_role(
    workspace_id: uuid.UUID, user_id: uuid.UUID, body: MemberRoleIn, access: Manager, db: DB
):
    try:
        await workspaces.set_role(db, access.workspace, user_id, workspaces.Role(body.role))
    except workspaces.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    except workspaces.LastManager as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    await db.commit()


@router.delete(
    "/{workspace_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        **MANAGER_ONLY,
        409: {"model": ErrorOut, "description": "Would remove last manager"},
    },
)
async def remove_member(workspace_id: uuid.UUID, user_id: uuid.UUID, access: Manager, db: DB):
    try:
        await workspaces.remove_member(db, access.workspace, user_id)
    except workspaces.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    except workspaces.LastManager as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    await db.commit()
