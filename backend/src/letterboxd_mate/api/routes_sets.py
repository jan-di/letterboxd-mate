import uuid

from fastapi import APIRouter, HTTPException, status

from ..services import sets
from .deps import DB, AnyMember, CurrentUser, Manager
from .schemas import (
    ERRORS,
    ErrorOut,
    MemberIn,
    MemberOut,
    MemberRoleIn,
    SetIn,
    SetOut,
)

NOT_FOUND = {404: {"model": ErrorOut, "description": "Set not found (or not a member)"}}
MANAGER_ONLY = {**NOT_FOUND, 403: {"model": ErrorOut, "description": "Manager role required"}}

router = APIRouter(prefix="/api/sets", tags=["sets"], responses=ERRORS)


def _out(set, role: sets.Role) -> SetOut:
    return SetOut(id=set.id, name=set.name, role=role.value)


def _member_out(user, role: sets.Role) -> MemberOut:
    return MemberOut(user_id=user.id, username=user.username, role=role.value)


@router.get("", response_model=list[SetOut])
async def list_sets(user: CurrentUser, db: DB):
    return [_out(w, r) for w, r in await sets.list_for_user(db, user)]


@router.post("", response_model=SetOut, status_code=status.HTTP_201_CREATED)
async def create_set(body: SetIn, user: CurrentUser, db: DB):
    try:
        set = await sets.create_set(db, user, body.name)
    except sets.InvalidName as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    await db.commit()
    return _out(set, sets.Role.MANAGER)


@router.get("/{set_id}", response_model=SetOut, responses=NOT_FOUND)
async def get_set(set_id: uuid.UUID, access: AnyMember):
    return _out(access.set, access.role)


@router.patch("/{set_id}", response_model=SetOut, responses=MANAGER_ONLY)
async def rename_set(set_id: uuid.UUID, body: SetIn, access: Manager, db: DB):
    try:
        await sets.rename_set(db, access.set, body.name)
    except sets.InvalidName as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    await db.commit()
    return _out(access.set, access.role)


@router.delete(
    "/{set_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=MANAGER_ONLY,
)
async def delete_set(set_id: uuid.UUID, access: Manager, db: DB):
    await sets.delete_set(db, access.set)
    await db.commit()


# --- members ---------------------------------------------------------------------------


@router.get("/{set_id}/members", response_model=list[MemberOut], responses=NOT_FOUND)
async def list_members(set_id: uuid.UUID, access: AnyMember, db: DB):
    return [_member_out(u, r) for u, r in await sets.list_members(db, access.set)]


@router.post(
    "/{set_id}/members",
    response_model=MemberOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        **MANAGER_ONLY,
        409: {"model": ErrorOut, "description": "Already a member"},
        422: {"model": ErrorOut, "description": "Unknown user or invalid request"},
    },
)
async def add_member(set_id: uuid.UUID, body: MemberIn, access: Manager, db: DB):
    try:
        user = await sets.add_member(db, access.set, body.username, sets.Role(body.role))
    except sets.AlreadyMember as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    except sets.UnknownUser as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    await db.commit()
    return _member_out(user, sets.Role(body.role))


@router.patch(
    "/{set_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        **MANAGER_ONLY,
        409: {"model": ErrorOut, "description": "Would remove last manager"},
    },
)
async def change_role(
    set_id: uuid.UUID, user_id: uuid.UUID, body: MemberRoleIn, access: Manager, db: DB
):
    try:
        await sets.set_role(db, access.set, user_id, sets.Role(body.role))
    except sets.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    except sets.LastManager as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    await db.commit()


@router.delete(
    "/{set_id}/members/{user_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        **MANAGER_ONLY,
        409: {"model": ErrorOut, "description": "Would remove last manager"},
    },
)
async def remove_member(set_id: uuid.UUID, user_id: uuid.UUID, access: Manager, db: DB):
    try:
        await sets.remove_member(db, access.set, user_id)
    except sets.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    except sets.LastManager as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    await db.commit()
