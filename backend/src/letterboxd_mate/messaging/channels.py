"""Channel handlers (docs/spec/channels.md): how a message reaches a channel.

The app feed needs no handler: the stored message is the feed. External channel types (Telegram,
mail, ...) register a handler here that converts a message into their native form and delivers it.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import exists, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import ChannelLetterboxdUser, Message, WorkspaceChannel


@dataclass(frozen=True)
class Channel:
    kind: str  # the channel type, the key of HANDLERS
    destination: str  # e.g. a chat id; also the throttle key of its deliveries
    language: str = "en"  # the language of its messages


class ChannelHandler(Protocol):
    queue: str  # the task queue of its deliveries (carries the rate limit, see worker.md)
    languages: tuple[str, ...]  # the languages it can present messages in; empty: no choice

    async def deliver(self, db: AsyncSession, message: Message, channel: Channel, ctx: Any) -> None:
        """Convert the message and send it. Runs as a task, so it may be retried: it must be
        safe to call again after a failure."""

    async def send_test(self, channel: Channel, workspace_name: str, url: str, ctx: Any) -> None:
        """Send a short test message right away (not queued); raises if it cannot be sent. `url`:
        the workspace's settings in the web app."""


HANDLERS: dict[str, ChannelHandler] = {}


def record_result(row: WorkspaceChannel, error: str | None) -> None:
    """Remember how the latest attempt to send through a channel went (None: it worked)."""
    row.last_attempt_at = datetime.now(UTC)
    row.last_ok = error is None
    row.last_error = error[:300] if error else None


async def external_channels(
    db: AsyncSession, workspace_id, letterboxd_id: str | None = None
) -> list[Channel]:
    """The external channels of a workspace that take a message about the Letterboxd user
    `letterboxd_id` (the app feed is implicit): enabled ones that are not restricted to other
    users. A message without a user only goes to unrestricted channels."""
    stmt = select(WorkspaceChannel).where(
        WorkspaceChannel.workspace_id == workspace_id, WorkspaceChannel.enabled
    )
    selected = exists().where(
        ChannelLetterboxdUser.channel_id == WorkspaceChannel.id,
        ChannelLetterboxdUser.letterboxd_id == letterboxd_id,
    )
    stmt = stmt.where(~WorkspaceChannel.users_restricted | selected)
    rows = await db.scalars(stmt.order_by(WorkspaceChannel.created_at, WorkspaceChannel.id))
    return [Channel(row.type, row.destination, row.language) for row in rows]


from . import telegram_handler  # noqa: E402,F401  (registers the handler of the Telegram channel)
