"""External channels of a workspace and Telegram pairing (docs/spec/channels.md).
Callers own the transaction."""

import logging
import re
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession
from telegram import Chat, Update
from telegram.error import TelegramError

from ..messaging import channels as messaging
from ..messaging import telegram_format as fmt
from ..messaging.telegram_handler import TelegramHandler, describe
from ..models import (
    ChannelLetterboxdUser,
    LetterboxdUser,
    TelegramPairing,
    Workspace,
    WorkspaceChannel,
    WorkspaceLetterboxdUser,
)
from ..security import hash_token, new_token

log = logging.getLogger(__name__)

PAIRING_TTL = timedelta(minutes=15)
PAIRING_CHATS = ("private", "group")
# /pair <code>, and /start <code> (what the "Start" button of the link sends); /start alone and
# /settings just answer. In a group a command can be addressed to one bot: /pair@bot <code>.
COMMAND = re.compile(r"^/(start|pair|settings)(?:@(\w+))?(?:\s+(\S+))?$")


class ChannelError(Exception):
    """Base class; the message is safe to show to users."""


class NotFound(ChannelError):
    pass


class InvalidInput(ChannelError):
    pass


async def list_channels(db: AsyncSession, workspace: Workspace) -> list[WorkspaceChannel]:
    return list(
        await db.scalars(
            select(WorkspaceChannel)
            .where(WorkspaceChannel.workspace_id == workspace.id)
            .order_by(WorkspaceChannel.created_at, WorkspaceChannel.id)
        )
    )


async def get_channel(
    db: AsyncSession, workspace: Workspace, channel_id: uuid.UUID
) -> WorkspaceChannel:
    channel = await db.get(WorkspaceChannel, channel_id)
    if channel is None or channel.workspace_id != workspace.id:
        raise NotFound("Channel not found.")
    return channel


class Unset:
    """Marks a setting that was not given, as opposed to None (which means "all users")."""


UNSET = Unset()


async def users_of(
    db: AsyncSession, channels: list[WorkspaceChannel]
) -> dict[uuid.UUID, list[LetterboxdUser]]:
    """The Letterboxd users restricted channels are restricted to (possibly none). Channels that
    use all users are absent."""
    result: dict[uuid.UUID, list[LetterboxdUser]] = {
        c.id: [] for c in channels if c.users_restricted
    }
    rows = await db.execute(
        select(ChannelLetterboxdUser.channel_id, LetterboxdUser)
        .join(LetterboxdUser, LetterboxdUser.id == ChannelLetterboxdUser.letterboxd_id)
        .where(ChannelLetterboxdUser.channel_id.in_(list(result)))
        .order_by(LetterboxdUser.username, LetterboxdUser.id)
    )
    for channel_id, user in rows:
        result[channel_id].append(user)
    return result


async def update_channel(
    db: AsyncSession,
    channel: WorkspaceChannel,
    *,
    enabled: bool | None = None,
    language: str | None = None,
    letterboxd_user_ids: list[str] | None | Unset = UNSET,
) -> None:
    """`letterboxd_user_ids`: a list restricts the channel to those users of its workspace,
    None uses all of them again, UNSET leaves it as it is. `language`: only for channel types
    that offer it."""
    if enabled is not None:
        channel.enabled = enabled
    if language is not None:
        if language not in messaging.HANDLERS[channel.type].languages:
            raise InvalidInput("This channel does not support that language.")
        channel.language = language
    if not isinstance(letterboxd_user_ids, Unset):
        await _set_users(db, channel, letterboxd_user_ids)
    await db.flush()


async def _set_users(db: AsyncSession, channel: WorkspaceChannel, ids: list[str] | None) -> None:
    if ids is None:
        channel.users_restricted = False
        await db.execute(
            delete(ChannelLetterboxdUser).where(ChannelLetterboxdUser.channel_id == channel.id)
        )
        return
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise InvalidInput("Select at least one Letterboxd user, or use all of them.")
    in_workspace = set(
        await db.scalars(
            select(WorkspaceLetterboxdUser.letterboxd_id).where(
                WorkspaceLetterboxdUser.workspace_id == channel.workspace_id,
                WorkspaceLetterboxdUser.letterboxd_id.in_(ids),
            )
        )
    )
    if any(i not in in_workspace for i in ids):
        raise InvalidInput("That Letterboxd user is not in this workspace.")
    channel.users_restricted = True
    await db.execute(
        delete(ChannelLetterboxdUser).where(
            ChannelLetterboxdUser.channel_id == channel.id,
            ChannelLetterboxdUser.letterboxd_id.not_in(ids),
        )
    )
    current = set(
        await db.scalars(
            select(ChannelLetterboxdUser.letterboxd_id).where(
                ChannelLetterboxdUser.channel_id == channel.id
            )
        )
    )
    for i in ids:
        if i not in current:
            db.add(ChannelLetterboxdUser(channel_id=channel.id, letterboxd_id=i))


async def delete_channel(db: AsyncSession, channel: WorkspaceChannel) -> None:
    await db.delete(channel)
    await db.flush()


def workspace_url(settings: Any, workspace_id: uuid.UUID) -> str:
    """Where a workspace is managed in the web app."""
    return f"{settings.public_url.rstrip('/')}/workspaces/{workspace_id}/settings"


async def send_test(channel: WorkspaceChannel, workspace: Workspace, ctx: Any) -> None:
    """Send the channel's test message right now. Raises whatever the handler raises."""
    handler = messaging.HANDLERS[channel.type]
    try:
        await handler.send_test(
            messaging.Channel(channel.type, channel.destination, channel.language),
            workspace.name,
            workspace_url(ctx.settings, workspace.id),
            ctx,
        )
    except TelegramError as e:
        messaging.record_result(channel, describe(e))
        raise
    messaging.record_result(channel, None)


# --- Telegram pairing -----------------------------------------------------------------------


async def create_pairing(
    db: AsyncSession, workspace: Workspace, chat: str
) -> tuple[TelegramPairing, str]:
    """Returns the pairing and its code; the code is not stored, only its hash."""
    await db.execute(delete(TelegramPairing).where(TelegramPairing.expires_at < _now()))
    code = new_token()
    pairing = TelegramPairing(
        id=uuid.uuid4(),
        workspace_id=workspace.id,
        code_hash=hash_token(code),
        chat=chat,
        expires_at=_now() + PAIRING_TTL,
    )
    db.add(pairing)
    await db.flush()
    await db.refresh(pairing, ["created_at"])
    return pairing, code


async def get_pairing(
    db: AsyncSession, workspace: Workspace, pairing_id: uuid.UUID
) -> TelegramPairing:
    pairing = await db.get(TelegramPairing, pairing_id)
    if pairing is None or pairing.workspace_id != workspace.id:
        raise NotFound("Pairing not found.")
    return pairing


def _chat_title(chat: Chat) -> str:
    return (chat.title if chat.type != "private" else chat.full_name or chat.username) or str(
        chat.id
    )


async def _connected_to(db: AsyncSession, chat_id: int, settings: Any) -> list[tuple[str, str]]:
    """Name and settings URL of the workspaces a chat is connected to."""
    rows = await db.execute(
        select(Workspace.name, Workspace.id)
        .join(WorkspaceChannel, WorkspaceChannel.workspace_id == Workspace.id)
        .where(WorkspaceChannel.type == "telegram", WorkspaceChannel.destination == str(chat_id))
        .order_by(Workspace.name)
    )
    return [(name, workspace_url(settings, wid)) for name, wid in rows]


async def _reply(handler: TelegramHandler, chat_id: int, message, ctx: Any) -> None:
    try:
        await handler.reply(chat_id, message, ctx)
    except TelegramError:
        log.warning("Could not answer in chat %s", chat_id, exc_info=True)


async def handle_update(
    db: AsyncSession, update: Update, handler: TelegramHandler, ctx: Any, username: str
) -> None:
    """Answer /start and complete a pairing with `/pair <code>` (or `/start <code>`). Everything
    else the bot receives is ignored. `username`: the bot's name, to ignore commands that are
    addressed to another bot."""
    message = update.message
    if message is None or not message.text:
        return
    found = COMMAND.match(message.text.strip())
    if found is None:
        return
    command, target, code = found.groups()
    if target is not None and target.lower() != username.lower():
        return  # for another bot of the group
    chat = message.chat
    # Answers to a chat that is not connected yet use the language of the person who wrote.
    lang = fmt.language_for(message.from_user.language_code if message.from_user else None)
    # In a group a bare command reaches every bot: only answer if it is addressed to us.
    answers = chat.type == "private" or target is not None
    if command == "settings":
        if answers:
            connected = await _connected_to(db, chat.id, ctx.settings)
            await _reply(handler, chat.id, fmt.settings_message(connected, lang), ctx)
        return
    if code is None:
        if answers:
            reply = (
                fmt.start_message(await _connected_to(db, chat.id, ctx.settings), lang)
                if command == "start"
                else fmt.pair_usage_message(lang)
            )
            await _reply(handler, chat.id, reply, ctx)
        return
    pairing = await db.scalar(
        select(TelegramPairing)
        .where(
            TelegramPairing.code_hash == hash_token(code),
            TelegramPairing.channel_id.is_(None),
            TelegramPairing.expires_at > _now(),
        )
        .with_for_update()
    )
    workspace = await db.get(Workspace, pairing.workspace_id) if pairing else None
    if pairing is None or workspace is None:
        if answers or command == "pair":
            await _reply(handler, chat.id, fmt.bad_code_message(lang), ctx)
        return
    channel = await db.scalar(
        select(WorkspaceChannel).where(
            WorkspaceChannel.workspace_id == workspace.id,
            WorkspaceChannel.type == "telegram",
            WorkspaceChannel.destination == str(chat.id),
        )
    )
    # A new channel starts in the language of the person who connected it; pairing an existing
    # channel again keeps its language.
    if channel is not None:
        lang = channel.language
    try:
        # The channel exists only if this works: it proves messages can be delivered.
        await handler.send_connected(
            chat.id, workspace.name, workspace_url(ctx.settings, workspace.id), lang, ctx
        )
    except TelegramError as e:
        pairing.error = describe(e)
        return
    if channel is None:
        channel = WorkspaceChannel(
            id=uuid.uuid4(),
            workspace_id=workspace.id,
            type="telegram",
            destination=str(chat.id),
            language=lang,
        )
        db.add(channel)
    channel.chat_type = chat.type
    channel.title = _chat_title(chat)[:200]
    await db.flush()
    pairing.channel_id = channel.id
    pairing.error = None


def _now() -> datetime:
    return datetime.now(UTC)
