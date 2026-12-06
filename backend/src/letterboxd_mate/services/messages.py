"""Writing and reading messages (docs/spec/channels.md). Callers own the transaction."""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, func, select, tuple_
from sqlalchemy.ext.asyncio import AsyncSession

from ..messaging import channels
from ..messaging.types import MessageData
from ..models import Message
from . import tasks

DELIVER_TASK = "channel.deliver"


async def publish(
    db: AsyncSession,
    set_id: uuid.UUID,
    action_id: uuid.UUID | None,
    data: MessageData,
    *,
    test: bool = False,
) -> Message:
    """Store the message (this is what the app feed shows) and, in the same transaction, enqueue
    one delivery task per external channel of the set."""
    message = Message(
        id=uuid.uuid4(),
        set_id=set_id,
        action_id=action_id,
        type=data.TYPE,
        version=data.VERSION,
        test=test,
        # Not the transaction's time: keeps the order of messages written in one run.
        created_at=func.clock_timestamp(),
        payload=data.model_dump(mode="json", exclude_none=True),
    )
    db.add(message)
    await db.flush()
    await db.refresh(message, ["created_at"])
    for channel in await channels.external_channels(
        db, set_id, getattr(getattr(data, "user", None), "id", None)
    ):
        handler = channels.HANDLERS.get(channel.kind)
        if handler is None:
            continue
        await tasks.enqueue(
            db,
            DELIVER_TASK,
            {
                "message_id": str(message.id),
                "kind": channel.kind,
                "destination": channel.destination,
            },
            queue=handler.queue,
            throttle_key=f"{channel.kind}:{channel.destination}",
            dedupe_key=f"{DELIVER_TASK}:{message.id}:{channel.kind}:{channel.destination}",
        )
    return message


def _cursor(m: Message) -> str:
    return f"{m.created_at.isoformat()}|{m.id}"


def _parse_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    when, _, ident = cursor.partition("|")
    return datetime.fromisoformat(when), uuid.UUID(ident)


async def feed(
    db: AsyncSession, set_id: uuid.UUID, *, limit: int, before: str | None = None
) -> tuple[list[Message], str | None]:
    """Newest first. Returns the page and the cursor for the next (older) one, if any.

    Raises ValueError for a malformed cursor."""
    stmt = select(Message).where(Message.set_id == set_id)
    if before:
        try:
            stmt = stmt.where(tuple_(Message.created_at, Message.id) < _parse_cursor(before))
        except ValueError:
            raise ValueError("Invalid cursor.") from None
    rows = list(
        await db.scalars(
            stmt.order_by(Message.created_at.desc(), Message.id.desc()).limit(limit + 1)
        )
    )
    page = rows[:limit]
    return page, (_cursor(page[-1]) if len(rows) > limit else None)


async def delete_tests(db: AsyncSession, set_id: uuid.UUID) -> int:
    """Remove the messages of test runs of a set (undelivered ones are dropped by the worker)."""
    res = await db.execute(delete(Message).where(Message.set_id == set_id, Message.test))
    return res.rowcount


async def purge(db: AsyncSession, older_than: timedelta) -> int:
    res = await db.execute(
        delete(Message).where(Message.created_at < datetime.now(UTC) - older_than)
    )
    return res.rowcount
