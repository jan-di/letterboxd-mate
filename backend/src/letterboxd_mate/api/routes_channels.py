"""External channels of a workspace and Telegram pairing (docs/spec/channels.md)."""

import time
import uuid

from fastapi import APIRouter, HTTPException, Request, status
from telegram.error import TelegramError

from ..messaging.channels import HANDLERS
from ..messaging.telegram_handler import describe
from ..models import TelegramPairing, WorkspaceChannel
from ..services import channels as service
from .deps import DB, AnyMember, Manager
from .schemas import (
    ERRORS,
    ChannelOut,
    ChannelsOut,
    ChannelUpdateIn,
    ErrorOut,
    LetterboxdUserOut,
    PairingCreateIn,
    PairingOut,
    PairingStatusOut,
)

NOT_FOUND = {404: {"model": ErrorOut, "description": "Workspace, channel or pairing not found"}}
MANAGER_ONLY = {**NOT_FOUND, 403: {"model": ErrorOut, "description": "Manager role required"}}
TEST_INTERVAL = 5.0  # seconds between test messages to one channel

router = APIRouter(
    prefix="/api/workspaces/{workspace_id}/channels", tags=["channels"], responses=ERRORS
)


def _out(c: WorkspaceChannel, users: dict | None = None) -> ChannelOut:
    selected = (users or {}).get(c.id)
    return ChannelOut(
        enabled=c.enabled,
        language=c.language if HANDLERS[c.type].languages else None,  # type: ignore[arg-type]
        letterboxd_users=[
            LetterboxdUserOut(
                id=u.id, username=u.username, display_name=u.display_name, avatar_url=u.avatar_url
            )
            for u in selected
        ]
        if selected is not None
        else None,
        id=c.id,
        type=c.type,  # type: ignore[arg-type]  # the database constrains it
        title=c.title,
        chat_type=c.chat_type,
        last_attempt_at=c.last_attempt_at,
        last_ok=c.last_ok,
        last_error=c.last_error,
    )


def _bot(request: Request):
    bot = request.app.state.telegram
    if bot is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The Telegram bot is not configured."
        )
    return bot


async def _bot_username(request: Request) -> str:
    """The bot's @name, asked from Telegram once."""
    state = request.app.state
    if state.telegram_username is None:
        try:
            state.telegram_username = (await _bot(request).get_me()).username
        except TelegramError as e:
            raise HTTPException(status.HTTP_502_BAD_GATEWAY, describe(e)) from None
    return state.telegram_username


@router.get("", response_model=ChannelsOut, responses=NOT_FOUND)
async def list_channels(workspace_id: uuid.UUID, access: AnyMember, db: DB, request: Request):
    channels = await service.list_channels(db, access.workspace)
    users = await service.users_of(db, channels)
    return ChannelsOut(
        telegram_configured=request.app.state.telegram is not None,
        items=[_out(c, users) for c in channels],
    )


@router.post(
    "/telegram/pairings",
    response_model=PairingOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        **MANAGER_ONLY,
        502: {"model": ErrorOut, "description": "Telegram failed"},
        503: {"model": ErrorOut, "description": "The Telegram bot is not configured"},
    },
)
async def create_pairing(
    workspace_id: uuid.UUID, body: PairingCreateIn, access: Manager, db: DB, request: Request
):
    """Start connecting a Telegram chat; the response says how."""
    username = await _bot_username(request)
    pairing, code = await service.create_pairing(db, access.workspace, body.chat)
    await db.commit()
    param = "start" if body.chat == "private" else "startgroup"
    return PairingOut(
        id=pairing.id,
        chat=body.chat,
        bot_username=username,
        url=f"https://t.me/{username}?{param}={code}",
        # In a group other bots may listen too: address ours.
        command=f"/pair@{username} {code}" if body.chat == "group" else f"/pair {code}",
        expires_at=pairing.expires_at,
    )


@router.get(
    "/telegram/pairings/{pairing_id}", response_model=PairingStatusOut, responses=MANAGER_ONLY
)
async def pairing_status(workspace_id: uuid.UUID, pairing_id: uuid.UUID, access: Manager, db: DB):
    """Polled by the UI while it waits for the message from Telegram."""
    try:
        pairing: TelegramPairing = await service.get_pairing(db, access.workspace, pairing_id)
    except service.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    channel = await db.get(WorkspaceChannel, pairing.channel_id) if pairing.channel_id else None
    if channel is not None:
        state = "done"
    elif pairing.expires_at <= service._now():
        state = "expired"
    else:
        state = "waiting"
    return PairingStatusOut(
        status=state,
        error=pairing.error if state == "waiting" else None,
        channel=_out(channel) if channel else None,
        expires_at=pairing.expires_at,
    )


@router.patch("/{channel_id}", response_model=ChannelOut, responses=MANAGER_ONLY)
async def update_channel(
    workspace_id: uuid.UUID,
    channel_id: uuid.UUID,
    body: ChannelUpdateIn,
    access: Manager,
    db: DB,
):
    try:
        channel = await service.get_channel(db, access.workspace, channel_id)
        await service.update_channel(
            db,
            channel,
            enabled=body.enabled,
            language=body.language,
            letterboxd_user_ids=(
                body.letterboxd_user_ids
                if "letterboxd_user_ids" in body.model_fields_set
                else service.UNSET
            ),
        )
    except service.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    except service.InvalidInput as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    out = _out(channel, await service.users_of(db, [channel]))
    await db.commit()
    return out


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MANAGER_ONLY)
async def delete_channel(workspace_id: uuid.UUID, channel_id: uuid.UUID, access: Manager, db: DB):
    try:
        channel = await service.get_channel(db, access.workspace, channel_id)
    except service.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    await service.delete_channel(db, channel)
    await db.commit()


@router.post(
    "/{channel_id}/test",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        **MANAGER_ONLY,
        429: {"model": ErrorOut, "description": "A test message was sent a moment ago"},
        502: {"model": ErrorOut, "description": "The channel could not be reached"},
        503: {"model": ErrorOut, "description": "The channel type is not configured"},
    },
)
async def test_channel(
    workspace_id: uuid.UUID, channel_id: uuid.UUID, access: Manager, db: DB, request: Request
):
    """Send a test message to the channel right now."""
    try:
        channel = await service.get_channel(db, access.workspace, channel_id)
    except service.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    _bot(request)
    last: dict[uuid.UUID, float] = request.app.state.channel_tests
    now = time.monotonic()
    if now - last.get(channel.id, -TEST_INTERVAL) < TEST_INTERVAL:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "A test message was just sent, wait a moment."
        )
    last[channel.id] = now
    try:
        await service.send_test(channel, access.workspace, request.app.state)
    except TelegramError as e:
        await db.commit()  # keeps the record of the failed attempt
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, describe(e)) from None
    await db.commit()
