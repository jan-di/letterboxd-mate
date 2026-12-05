"""Channel handlers (docs/spec/channels.md): how a message reaches a channel.

The app feed needs no handler: the stored message is the feed. External channel types (Telegram,
mail, ...) register a handler here that converts a message into their native form and delivers it.
"""

from dataclasses import dataclass
from typing import Any, Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Message


@dataclass(frozen=True)
class Channel:
    kind: str  # the channel type, the key of HANDLERS
    destination: str  # e.g. a chat id; also the throttle key of its deliveries


class ChannelHandler(Protocol):
    queue: str  # the task queue of its deliveries (carries the rate limit, see worker.md)

    async def deliver(self, db: AsyncSession, message: Message, channel: Channel, ctx: Any) -> None:
        """Convert the message and send it. Runs as a task, so it may be retried: it must be
        safe to call again after a failure."""


HANDLERS: dict[str, ChannelHandler] = {}


async def external_channels(db: AsyncSession, workspace_id) -> list[Channel]:
    """The external channels of a workspace. There are none yet (the app feed is implicit)."""
    return []
