"""The task queue (docs/spec/worker.md): enqueueing, claiming and bookkeeping.

Like every service this takes an `AsyncSession` and never commits; the caller (route, CLI or
worker) owns the transaction.
"""

import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import String, cast, delete, exists, func, select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Action, Task, WorkerHeartbeat

NOTIFY_CHANNEL = "mate_tasks"
OPEN = ("pending", "running")
FINISHED = ("done", "failed")
BACKOFF_BASE = timedelta(seconds=30)
BACKOFF_MAX = timedelta(hours=1)


def _now() -> datetime:
    return datetime.now(UTC)


def backoff(attempts: int) -> timedelta:
    """Delay before the next attempt, after `attempts` attempts have failed."""
    return min(BACKOFF_BASE * 2 ** max(attempts - 1, 0), BACKOFF_MAX)


def throttle_id(queue: str, throttle_key: str) -> str:
    return f"{queue}|{throttle_key}"


async def enqueue(
    db: AsyncSession,
    type: str,
    payload: dict | None = None,
    *,
    queue: str = "default",
    run_at: datetime | None = None,
    max_attempts: int = 3,
    dedupe_key: str | None = None,
    throttle_key: str | None = None,
) -> uuid.UUID | None:
    """Add a task. Returns its id, or None if an open task with the same `dedupe_key` exists."""
    stmt = (
        pg_insert(Task)
        .values(
            id=uuid.uuid4(),
            queue=queue,
            type=type,
            payload=payload or {},
            status="pending",
            run_at=run_at or func.now(),
            attempts=0,
            max_attempts=max_attempts,
            dedupe_key=dedupe_key,
            throttle_key=throttle_key,
        )
        .on_conflict_do_nothing(
            index_elements=["dedupe_key"], index_where=text("status IN ('pending', 'running')")
        )
        .returning(Task.id)
    )
    task_id = await db.scalar(stmt)
    if task_id is not None:
        # Delivered when the transaction commits: wakes the worker early.
        await db.execute(text("SELECT pg_notify(:c, :q)"), {"c": NOTIFY_CHANNEL, "q": queue})
    return task_id


async def enqueue_if_due(
    db: AsyncSession,
    type: str,
    interval: timedelta,
    *,
    dedupe_key: str,
    payload: dict | None = None,
    queue: str = "default",
) -> bool:
    """Enqueue unless a task with this `dedupe_key` was created within `interval`."""
    recent = await db.scalar(
        select(
            exists().where(Task.dedupe_key == dedupe_key, Task.created_at > func.now() - interval)
        )
    )
    if recent:
        return False
    return await enqueue(db, type, payload, queue=queue, dedupe_key=dedupe_key) is not None


async def enqueue_due_actions(
    db: AsyncSession, action_type: str, task_type: str, interval: timedelta, *, queue="default"
) -> int:
    """Enqueue `task_type` for each enabled action of `action_type` whose run is due."""
    key = func.concat(task_type, ":", cast(Action.id, String))
    recent = exists().where(Task.dedupe_key == key, Task.created_at > func.now() - interval)
    ids = (
        await db.scalars(
            select(Action.id).where(Action.type == action_type, Action.enabled, ~recent)
        )
    ).all()
    count = 0
    for action_id in ids:
        if await enqueue(
            db,
            task_type,
            {"action_id": str(action_id)},
            queue=queue,
            dedupe_key=f"{task_type}:{action_id}",
        ):
            count += 1
    return count


async def claim(db: AsyncSession, *, cooling: set[str] = frozenset()) -> Task | None:
    """Take the oldest due task that is not throttled, mark it running and count the attempt.

    `cooling` holds `throttle_id`s that must not be started now.
    """
    ident = func.concat(Task.queue, "|", Task.throttle_key)
    stmt = (
        select(Task)
        .where(Task.status == "pending", Task.run_at <= func.now())
        .order_by(Task.run_at, Task.created_at)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    if cooling:
        stmt = stmt.where(Task.throttle_key.is_(None) | ident.not_in(cooling))
    task = await db.scalar(stmt)
    if task is None:
        return None
    task.status = "running"
    task.attempts += 1
    task.started_at = _now()
    await db.flush()
    return task


async def finish(db: AsyncSession, task: Task) -> None:
    task.status = "done"
    task.finished_at = _now()
    task.error = None
    await db.flush()


async def fail(db: AsyncSession, task: Task, error: str, *, retry: bool = True) -> None:
    """Record a failed attempt: retry with backoff while attempts remain, else give up."""
    task.error = error[:2000]
    if retry and task.attempts < task.max_attempts:
        task.status = "pending"
        task.run_at = func.now() + backoff(task.attempts)
    else:
        task.status = "failed"
        task.finished_at = _now()
    await db.flush()


async def recover_interrupted(db: AsyncSession) -> int:
    """Startup: tasks still `running` were interrupted by a crash (there is only one worker)."""
    note = "Interrupted: the worker stopped while running this task."
    now = _now()
    running = Task.status == "running"
    retry = await db.execute(
        update(Task)
        .where(running, Task.attempts < Task.max_attempts)
        .values(status="pending", error=note, run_at=func.now())
    )
    gave_up = await db.execute(
        update(Task).where(running).values(status="failed", error=note, finished_at=now)
    )
    return retry.rowcount + gave_up.rowcount


async def next_due_in(db: AsyncSession) -> float | None:
    """Seconds until the earliest pending task is due (<= 0: already due); None if none pending.

    Computed by the database so that clock differences between hosts do not matter.
    """
    seconds = await db.scalar(
        select(func.extract("epoch", func.min(Task.run_at) - func.now())).where(
            Task.status == "pending"
        )
    )
    return None if seconds is None else float(seconds)  # (the driver returns a Decimal)


async def purge(db: AsyncSession, older_than: timedelta) -> int:
    res = await db.execute(
        delete(Task).where(Task.status.in_(FINISHED), Task.finished_at < _now() - older_than)
    )
    return res.rowcount


# --- heartbeat ---------------------------------------------------------------------------

HEARTBEAT_STALE = timedelta(seconds=60)


async def beat(db: AsyncSession, started_at: datetime, current_task: str | None) -> None:
    stmt = pg_insert(WorkerHeartbeat).values(
        id=1, started_at=started_at, last_seen=func.now(), current_task=current_task
    )
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=["id"],
            set_={
                "started_at": stmt.excluded.started_at,
                "last_seen": func.now(),
                "current_task": stmt.excluded.current_task,
            },
        )
    )


async def worker_state(db: AsyncSession) -> tuple[WorkerHeartbeat | None, bool]:
    """The heartbeat row (if the worker ever ran) and whether it is fresh (database clock)."""
    row = await db.scalar(select(WorkerHeartbeat))
    if row is None:
        return None, False
    fresh = await db.scalar(
        select(WorkerHeartbeat.last_seen >= func.now() - HEARTBEAT_STALE).where(
            WorkerHeartbeat.id == 1
        )
    )
    return row, bool(fresh)


# --- admin browsing ---------------------------------------------------------------------


async def status_counts(db: AsyncSession) -> dict[str, int]:
    rows = await db.execute(select(Task.status, func.count()).group_by(Task.status))
    counts = dict.fromkeys(("pending", "running", "done", "failed"), 0)
    counts.update({s: n for s, n in rows.all()})
    return counts


async def list_tasks(
    db: AsyncSession,
    *,
    status: str | None,
    queue: str | None,
    type: str,
    limit: int,
    offset: int,
) -> tuple[int, list[Task]]:
    where = []
    if status:
        where.append(Task.status == status)
    if queue:
        where.append(Task.queue == queue)
    if type.strip():
        like = type.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
        where.append(Task.type.ilike(f"%{like}%", escape="\\"))
    total = await db.scalar(select(func.count()).select_from(Task).where(*where)) or 0
    rows = await db.scalars(
        select(Task)
        .where(*where)
        .order_by(Task.created_at.desc(), Task.id)
        .limit(limit)
        .offset(offset)
    )
    return total, list(rows)


async def queue_names(db: AsyncSession) -> list[str]:
    return list(await db.scalars(select(Task.queue).distinct().order_by(Task.queue)))
