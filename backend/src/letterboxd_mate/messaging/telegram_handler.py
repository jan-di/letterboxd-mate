"""The Telegram channel handler (docs/spec/channels.md#telegram): sends messages through the
application's one bot. `ctx.telegram` is a `telegram.Bot` (None if no token is configured)."""

import asyncio
import logging
from typing import Any

from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from telegram import Bot, LinkPreviewOptions
from telegram.error import BadRequest, RetryAfter, TelegramError
from telegram.request import HTTPXRequest

from ..models import Message, SetChannel
from . import telegram_format as fmt
from .channels import HANDLERS, record_result
from .types import TYPES

log = logging.getLogger(__name__)

# Seconds between the chat messages of one message. Telegram allows about one message per second
# in a private chat and 20 per minute in a group.
PART_DELAY_PRIVATE = 1.0
PART_DELAY_GROUP = 3.0
RETRY_AFTER_MAX = 60  # seconds: longer waits that Telegram asks for fail the task instead
SEND_ATTEMPTS = 3
QUEUE = "telegram"


def part_delay(chat_id: str) -> float:
    return PART_DELAY_GROUP if int(chat_id) < 0 else PART_DELAY_PRIVATE


def make_bot(token: SecretStr | None) -> Bot | None:
    if not token:
        return None
    request = HTTPXRequest(connect_timeout=10, read_timeout=30, write_timeout=30, pool_timeout=10)
    return Bot(token.get_secret_value(), request=request)


def describe(e: TelegramError) -> str:
    """A short reason, safe to show to the manager (Telegram's errors never contain the token)."""
    return f"Telegram: {e.message}"[:300]


def _seconds(retry_after) -> float:
    return retry_after.total_seconds() if hasattr(retry_after, "total_seconds") else retry_after


async def send(bot: Bot, chat_id: str, m: fmt.ChatMessage) -> None:
    """Send one chat message. If Telegram says to slow down (flood control), wait as long as it
    asks and try again: the message was not sent, so nothing is duplicated."""
    for attempt in range(1, SEND_ATTEMPTS + 1):
        try:
            await _send_once(bot, chat_id, m)
            return
        except RetryAfter as e:
            wait = _seconds(e.retry_after)
            if attempt == SEND_ATTEMPTS or wait > RETRY_AFTER_MAX:
                raise
            log.warning("Telegram flood control: waiting %.0f s", wait)
            await asyncio.sleep(wait + 1)


async def _send_once(bot: Bot, chat_id: str, m: fmt.ChatMessage) -> None:
    common = {"chat_id": int(chat_id), "parse_mode": m.parse_mode, "disable_notification": m.silent}
    if m.photo_url:
        try:
            await bot.send_photo(photo=m.photo_url, caption=m.text, **common)
            return
        except BadRequest as e:
            # Telegram could not load the picture (or the caption is too long): send the text.
            log.warning("Photo not accepted by Telegram, sending text instead: %s", e.message)
    extra = {"link_preview_options": LinkPreviewOptions(is_disabled=True)} if m.no_preview else {}
    await bot.send_message(text=m.text, **common, **extra)


def _bot(ctx: Any) -> Bot:
    bot = getattr(ctx, "telegram", None)
    if bot is None:
        raise RuntimeError("The Telegram bot is not configured (MATE_TELEGRAM_BOT_TOKEN).")
    return bot


class TelegramHandler:
    queue = QUEUE
    languages = fmt.LANGUAGES

    async def deliver(self, db: AsyncSession, message: Message, channel: Any, ctx: Any) -> None:
        row = await db.scalar(
            select(SetChannel).where(
                SetChannel.set_id == message.set_id,
                SetChannel.type == "telegram",
                SetChannel.destination == channel.destination,
            )
        )
        if row is None or not row.enabled:  # removed or disabled after the delivery was enqueued
            return
        cls = TYPES[message.type]
        if message.version != cls.VERSION:
            raise RuntimeError(f"Unsupported {message.type} message version {message.version}")
        parts = fmt.render(cls.model_validate(message.payload), row.language)
        if message.test:
            parts = fmt.mark_test(parts, row.language)
        bot = _bot(ctx)
        for i, part in enumerate(parts):
            if i:
                await asyncio.sleep(part_delay(channel.destination))
            try:
                await send(bot, channel.destination, part)
            except TelegramError as e:
                record_result(row, describe(e))
                if i == 0:
                    # The task is rolled back for its retry; the record must survive that.
                    await db.commit()
                    raise  # nothing was sent yet: the task may retry
                # Retrying would send the earlier parts again.
                log.exception(
                    "Message %s: part %d of %d was not delivered", message.id, i + 1, len(parts)
                )
                return
        record_result(row, None)

    async def send_test(self, channel: Any, set_name: str, url: str, ctx: Any) -> None:
        message = fmt.check_message(set_name, url, channel.language)
        await send(_bot(ctx), channel.destination, message)

    async def reply(self, chat_id: int, message: fmt.ChatMessage, ctx: Any) -> None:
        await send(_bot(ctx), str(chat_id), message)

    async def send_connected(
        self, chat_id: int, set_name: str, url: str, lang: str, ctx: Any
    ) -> None:
        await send(_bot(ctx), str(chat_id), fmt.connected_message(set_name, url, lang))


HANDLERS["telegram"] = TelegramHandler()
