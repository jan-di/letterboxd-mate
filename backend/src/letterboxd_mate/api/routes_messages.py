"""The app feed of a set (docs/spec/channels.md#app-feed): readable by all members."""

import uuid

from fastapi import APIRouter, HTTPException, Query, status

from ..services import messages
from .deps import DB, AnyMember, Manager
from .schemas import ERRORS, ErrorOut, MessagesOut

MANAGER_ONLY = {403: {"model": ErrorOut, "description": "Manager role required"}}

router = APIRouter(
    prefix="/api/sets/{set_id}/messages",
    tags=["messages"],
    responses={
        **ERRORS,
        404: {"model": ErrorOut, "description": "Set not found (or not a member)"},
    },
)


@router.get("", response_model=MessagesOut)
async def feed(
    set_id: uuid.UUID,
    access: AnyMember,
    db: DB,
    limit: int = Query(30, ge=1, le=100),
    before: str | None = Query(None, max_length=100),
):
    try:
        page, next_cursor = await messages.feed(db, set_id, limit=limit, before=before)
    except ValueError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    return MessagesOut(items=page, next_cursor=next_cursor)


@router.delete("/test", status_code=status.HTTP_204_NO_CONTENT, responses=MANAGER_ONLY)
async def delete_test_messages(set_id: uuid.UUID, access: Manager, db: DB):
    """Remove all messages that came from test runs of the set's actions."""
    await messages.delete_tests(db, set_id)
    await db.commit()
