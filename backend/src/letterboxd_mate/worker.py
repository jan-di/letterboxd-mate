"""The background worker (docs/spec/worker.md): scheduler + executor in one process.

Run with `mate worker`. There must be exactly one; an advisory lock enforces it.
"""

import asyncio
import logging
import signal
import time
import uuid
from collections.abc import Awaitable, Callable
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from telegram import Bot
from telegram.error import TelegramError

from . import migrate
from .config import Settings
from .db import make_engine, make_sessionmaker, wait_for_db
from .kinoheld import KinoheldClient, KinoheldError
from .letterboxd import LetterboxdClient, LetterboxdError
from .messaging import channels
from .messaging.telegram_handler import QUEUE as TELEGRAM_QUEUE
from .messaging.telegram_handler import make_bot
from .messaging.telegram_profile import sync_profile
from .models import Action, Message, Task
from .services import activity, activity_cache, cinema_program, tracking
from .services import channels as channels_svc
from .services import messages as messages_svc
from .services import tasks as svc
from .services.action_runs import record_run

log = logging.getLogger(__name__)

LOCK_KEY = 0x6D617465  # "mate": the advisory lock held by the one running worker
SCHEDULER_INTERVAL = 15.0
MAX_SLEEP = 60.0
SCHEMA_WAIT = 60.0
PAIRING_IDLE = 60.0  # seconds to wait when there is no bot


@dataclass
class WorkerContext:
    """What handlers may use besides the database session."""

    settings: Settings
    kinoheld: KinoheldClient
    letterboxd: LetterboxdClient | None
    telegram: Bot | None = None  # the application's one bot, if a token is configured


Handler = Callable[[AsyncSession, Task, WorkerContext], Awaitable[None]]
HANDLERS: dict[str, Handler] = {}


def handler(task_type: str) -> Callable[[Handler], Handler]:
    """Register the function that runs tasks of `task_type`.

    It runs in a transaction that is committed together with the task being marked done, so its
    effects and its completion are atomic. It must be idempotent where it talks to the outside.
    """

    def register(fn: Handler) -> Handler:
        HANDLERS[task_type] = fn
        return fn

    return register


@dataclass(frozen=True)
class QueueConfig:
    # Minimum time between the starts of two tasks with the same throttle_key.
    min_interval: timedelta = timedelta(0)


# Queues with special behaviour; any other queue name behaves like an unthrottled queue.
QUEUES: dict[str, QueueConfig] = {
    # Telegram: 1 message/s per private chat, 20/min per group (docs/spec/worker.md).
    TELEGRAM_QUEUE: QueueConfig(min_interval=timedelta(seconds=3)),
}


@dataclass(frozen=True)
class Periodic:
    """A global job: created whenever no task of its type was created within `interval`."""

    task_type: str
    interval: timedelta


@dataclass(frozen=True)
class ActionSchedule:
    """Runs of one action type: `task_type` per enabled action, every `interval`."""

    action_type: str
    task_type: str
    interval: timedelta
    queue: str = "default"


PERIODIC = [
    Periodic("housekeeping.purge_tasks", timedelta(days=1)),
    Periodic("housekeeping.purge_messages", timedelta(days=1)),
    Periodic("housekeeping.purge_activity", timedelta(days=1)),
]
# Filled as action types get their trigger specified (docs/spec/worker.md#scheduler).
ACTION_SCHEDULES = [
    ActionSchedule("track_list", "action.track_list.run", timedelta(hours=1)),
    ActionSchedule("track_dynamic_list", "action.track_dynamic_list.run", timedelta(hours=1)),
    ActionSchedule("activity", "action.activity.run", timedelta(minutes=2)),
    ActionSchedule("cinema_program", "action.cinema_program.run", timedelta(hours=1)),
]


@handler("housekeeping.purge_tasks")
async def purge_tasks(db: AsyncSession, task: Task, ctx: WorkerContext) -> None:
    n = await svc.purge(db, timedelta(days=ctx.settings.task_retention_days))
    log.info("Purged %d finished tasks", n)


@handler("housekeeping.purge_messages")
async def purge_messages(db: AsyncSession, task: Task, ctx: WorkerContext) -> None:
    n = await messages_svc.purge(db, timedelta(days=ctx.settings.message_retention_days))
    log.info("Purged %d old messages", n)


@handler("housekeeping.purge_activity")
async def purge_activity(db: AsyncSession, task: Task, ctx: WorkerContext) -> None:
    n = await activity_cache.purge(db, activity_cache.ACTIVITY_RETENTION)
    log.info("Purged %d cached activity items", n)


def describe_failure(e: Exception) -> str:
    """What the action shows about a failed run: the messages of Letterboxd's and Kinoheld's
    errors are safe to show to users, other errors are not (they stay in the task and the log)."""
    if isinstance(e, LetterboxdError | KinoheldError):
        return str(e) or type(e).__name__
    return "Unexpected error, see the worker log."


async def _record_failure(db: AsyncSession, action_id: uuid.UUID, e: Exception) -> None:
    """Remember a failed run on the action: the run's own changes are rolled back first."""
    await db.rollback()
    action = await db.get(Action, action_id)
    if action is not None:
        await record_run(db, action, describe_failure(e))
        await db.commit()


async def _run_activity(db: AsyncSession, task: Task, ctx: WorkerContext) -> None:
    if ctx.letterboxd is None:
        raise RuntimeError("The Letterboxd integration is not configured.")
    action_id = uuid.UUID(task.payload["action_id"])
    try:
        n = await activity.run(db, ctx.letterboxd, action_id, force=bool(task.payload.get("force")))
    except Exception as e:
        await _record_failure(db, action_id, e)
        raise
    log.info("Action %s produced %d messages", action_id, n)


handler("action.activity.run")(_run_activity)


async def _run_track(db: AsyncSession, task: Task, ctx: WorkerContext) -> None:
    if ctx.letterboxd is None:
        raise RuntimeError("The Letterboxd integration is not configured.")
    action_id = uuid.UUID(task.payload["action_id"])
    try:
        n = await tracking.run(db, ctx.letterboxd, action_id, force=bool(task.payload.get("force")))
    except Exception as e:
        await _record_failure(db, action_id, e)
        raise
    log.info("Action %s produced %d messages", action_id, n)


handler("action.track_list.run")(_run_track)
handler("action.track_dynamic_list.run")(_run_track)


async def _run_cinema_program(db: AsyncSession, task: Task, ctx: WorkerContext) -> None:
    if ctx.letterboxd is None:
        raise RuntimeError("The Letterboxd integration is not configured.")
    action_id = uuid.UUID(task.payload["action_id"])
    try:
        n = await cinema_program.run(
            db,
            ctx.kinoheld,
            ctx.letterboxd,
            action_id,
            force=bool(task.payload.get("force")),
            grace=timedelta(hours=ctx.settings.cinema_removal_grace_hours),
        )
    except Exception as e:
        await _record_failure(db, action_id, e)
        raise
    log.info("Action %s produced %d messages", action_id, n)


handler("action.cinema_program.run")(_run_cinema_program)


@handler(messages_svc.DELIVER_TASK)
async def deliver_message(db: AsyncSession, task: Task, ctx: WorkerContext) -> None:
    """Hand a stored message to an external channel's handler."""
    message = await db.get(Message, uuid.UUID(task.payload["message_id"]))
    if message is None:  # purged or its set was deleted: nothing to deliver
        return
    kind = task.payload["kind"]
    channel_handler = channels.HANDLERS.get(kind)
    if channel_handler is None:
        raise RuntimeError(f"No handler for channel type {kind!r}")
    channel = channels.Channel(kind, task.payload["destination"])
    await channel_handler.deliver(db, message, channel, ctx)


class WorkerAlreadyRunning(RuntimeError):
    pass


@dataclass
class Worker:
    settings: Settings
    periodic: list[Periodic] = field(default_factory=lambda: list(PERIODIC))
    action_schedules: list[ActionSchedule] = field(default_factory=lambda: list(ACTION_SCHEDULES))
    scheduler_interval: float = SCHEDULER_INTERVAL

    def __post_init__(self) -> None:
        self.stop = asyncio.Event()
        self._wake = asyncio.Event()
        self._cooling: dict[str, float] = {}  # throttle id -> monotonic time it may start again
        self.started_at = datetime.now(UTC)
        self.current_task: str | None = None  # type of the running task, for the heartbeat
        self._lock_conn = None  # raw asyncpg connection holding the advisory lock
        self._bot_username: str | None = None  # asked from Telegram on first use
        self.engine = make_engine(self.settings.database_url)
        self.sessionmaker: async_sessionmaker[AsyncSession] = make_sessionmaker(self.engine)
        cfg = self.settings
        self.ctx = WorkerContext(
            cfg,
            KinoheldClient(url=cfg.kinoheld_url),
            LetterboxdClient(
                cfg.letterboxd_client_id, cfg.letterboxd_client_secret.get_secret_value()
            )
            if cfg.letterboxd_client_id and cfg.letterboxd_client_secret
            else None,
            make_bot(cfg.telegram_bot_token),
        )

    # --- lifecycle -----------------------------------------------------------------------

    async def run(self) -> None:
        try:
            await wait_for_db(self.engine)
            await self._wait_for_schema()
            async with self._exclusive():
                async with self.sessionmaker() as db:
                    n = await svc.recover_interrupted(db)
                    await db.commit()
                if n:
                    log.warning("Recovered %d interrupted tasks", n)
                log.info("Worker started")
                async with asyncio.TaskGroup() as tg:
                    tg.create_task(self._scheduler_loop())
                    tg.create_task(self._executor_loop())
                    tg.create_task(self._pairing_loop())
                    tg.create_task(self._sync_bot_profile())
                log.info("Worker stopped")
        finally:
            await self.aclose()

    async def aclose(self) -> None:
        await self.ctx.kinoheld.aclose()
        if self.ctx.letterboxd is not None:
            await self.ctx.letterboxd.aclose()
        await self.engine.dispose()

    def install_signal_handlers(self) -> None:
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, self.request_stop)

    def request_stop(self) -> None:
        self.stop.set()
        self._wake.set()

    async def _wait_for_schema(self) -> None:
        deadline = time.monotonic() + SCHEMA_WAIT
        while True:
            async with self.engine.connect() as conn:
                if await conn.run_sync(migrate.is_current):
                    return
            if time.monotonic() >= deadline:
                raise RuntimeError("Database schema is not current; start the API first.")
            log.warning("Database schema is not current yet, waiting for the API to migrate...")
            await asyncio.sleep(2)

    @asynccontextmanager
    async def _exclusive(self):
        """Hold the advisory lock and listen for NOTIFY, both on one dedicated connection."""
        conn = await self.engine.connect()
        try:
            raw = (await conn.get_raw_connection()).driver_connection
            if not await raw.fetchval("SELECT pg_try_advisory_lock($1)", LOCK_KEY):
                raise WorkerAlreadyRunning("Another worker is already running.")
            await raw.add_listener(svc.NOTIFY_CHANNEL, lambda *_: self._wake.set())
            self._lock_conn = raw
            yield
        finally:
            self._lock_conn = None
            await conn.invalidate()  # closing the connection releases the lock
            await conn.close()

    async def _check_lock_connection(self) -> None:
        # The lock lives and dies with this connection: if it is gone we must not keep working.
        await self._lock_conn.fetchval("SELECT 1")

    # --- scheduler -----------------------------------------------------------------------

    async def _scheduler_loop(self) -> None:
        while not self.stop.is_set():
            await self._check_lock_connection()
            try:
                await self.heartbeat()
            except Exception:
                log.exception("Heartbeat failed")
            try:
                await self.schedule_once()
            except Exception:
                log.exception("Scheduler run failed")
            try:
                await asyncio.wait_for(self.stop.wait(), self.scheduler_interval)
            except TimeoutError:
                pass

    async def heartbeat(self) -> None:
        async with self.sessionmaker() as db:
            await svc.beat(db, self.started_at, self.current_task)
            await db.commit()

    async def schedule_once(self) -> None:
        """Create the tasks that are due."""
        async with self.sessionmaker() as db:
            for job in self.periodic:
                await svc.enqueue_if_due(db, job.task_type, job.interval, dedupe_key=job.task_type)
            for sched in self.action_schedules:
                await svc.enqueue_due_actions(
                    db, sched.action_type, sched.task_type, sched.interval, queue=sched.queue
                )
            await db.commit()

    # --- Telegram pairing ----------------------------------------------------------------

    async def _sync_bot_profile(self) -> None:
        """Set the bot's public profile once at startup (docs/spec/worker.md#bot-profile). Never
        fatal: the worker is useful without it."""
        if self.ctx.telegram is None:
            return
        try:
            await sync_profile(
                self.ctx.telegram,
                public_url=self.settings.public_url,
                name=self.settings.telegram_bot_name,
            )
        except Exception:
            log.exception("Setting the Telegram bot profile failed")

    async def _pairing_loop(self) -> None:
        """Listen to the bot: it answers /start and completes pairings with /pair
        (docs/spec/worker.md#telegram-bot). The one consumer of the bot's updates."""
        bot = self.ctx.telegram
        offset: int | None = None
        while not self.stop.is_set():
            wait = 0.0
            try:
                if bot is None:
                    wait = PAIRING_IDLE
                else:
                    offset = await self.pair_once(bot, offset)
            except Exception:
                log.exception("Telegram bot failed")
                wait = 5.0
            if wait:
                try:
                    await asyncio.wait_for(self.stop.wait(), wait)
                except TimeoutError:
                    pass

    async def pair_once(
        self, bot: Bot, offset: int | None, *, poll_timeout: int = 10
    ) -> int | None:
        """Fetch the bot's updates once (long poll) and handle them. Returns the next offset."""
        if self._bot_username is None:
            self._bot_username = (await bot.get_me()).username
        # The long poll must not hold up a shutdown: stop it as soon as the worker is stopped.
        fetch = asyncio.create_task(
            bot.get_updates(
                offset=offset,
                timeout=poll_timeout,
                read_timeout=poll_timeout + 10,
                allowed_updates=["message"],
            )
        )
        stopped = asyncio.create_task(self.stop.wait())
        await asyncio.wait({fetch, stopped}, return_when=asyncio.FIRST_COMPLETED)
        stopped.cancel()
        if not fetch.done():
            fetch.cancel()
            return offset
        try:
            updates = fetch.result()
        except TelegramError:
            log.exception("Fetching Telegram updates failed")
            await asyncio.sleep(5)
            return offset
        for update in updates:
            try:
                async with self.sessionmaker() as db:
                    await channels_svc.handle_update(
                        db, update, channels.HANDLERS["telegram"], self.ctx, self._bot_username
                    )
                    await db.commit()
            except Exception:  # one bad update must not block the ones after it
                log.exception("Handling Telegram update %s failed", update.update_id)
            offset = update.update_id + 1
        return offset

    # --- executor ------------------------------------------------------------------------

    async def _executor_loop(self) -> None:
        while not self.stop.is_set():
            # Cleared before looking for work, so a NOTIFY arriving meanwhile is not lost.
            self._wake.clear()
            try:
                ran = await self.run_next()
            except Exception:
                log.exception("Executor failed")
                ran = False
                await self._sleep(5)
            if not ran:
                try:
                    timeout = await self._idle_timeout()
                except Exception:
                    log.exception("Executor failed")
                    timeout = 5
                await self._sleep(timeout)

    def _cooling_ids(self) -> set[str]:
        now = time.monotonic()
        self._cooling = {k: t for k, t in self._cooling.items() if t > now}
        return set(self._cooling)

    async def _idle_timeout(self) -> float:
        timeout = MAX_SLEEP
        async with self.sessionmaker() as db:
            due_in = await svc.next_due_in(db)
        if due_in is not None and due_in > 0:  # already due means throttled: see below
            timeout = min(timeout, due_in)
        if self._cooling:
            timeout = min(timeout, min(self._cooling.values()) - time.monotonic())
        return max(timeout, 0.05)

    async def _sleep(self, seconds: float) -> None:
        try:
            await asyncio.wait_for(self._wake.wait(), seconds)
        except TimeoutError:
            pass

    async def run_next(self) -> bool:
        """Claim and run one task. Returns False if nothing was runnable."""
        async with self.sessionmaker() as db:
            task = await svc.claim(db, cooling=self._cooling_ids())
            await db.commit()
        if task is None:
            return False
        cfg = QUEUES.get(task.queue)
        if cfg and cfg.min_interval and task.throttle_key:
            ident = svc.throttle_id(task.queue, task.throttle_key)
            self._cooling[ident] = time.monotonic() + cfg.min_interval.total_seconds()
        await self._execute(task)
        return True

    async def _execute(self, task: Task) -> None:
        started = time.monotonic()
        self.current_task = task.type
        try:
            await self._run_handler(task, started)
        finally:
            self.current_task = None

    async def _run_handler(self, task: Task, started: float) -> None:
        log.info("Task %s %s (queue %s) started", task.id, task.type, task.queue)
        fn = HANDLERS.get(task.type)
        try:
            if fn is None:
                async with self.sessionmaker() as db:
                    await self._mark_failed(
                        db, task, f"Unknown task type {task.type!r}", retry=False
                    )
                log.error("Task %s: unknown type %s", task.id, task.type)
                return
            async with self.sessionmaker() as db:
                async with asyncio.timeout(self.settings.task_timeout_seconds):
                    await fn(db, task, self.ctx)
                current = await db.get(Task, task.id)
                await svc.finish(db, current)
                await db.commit()
            log.info("Task %s %s done in %.2fs", task.id, task.type, time.monotonic() - started)
        except Exception as e:
            log.exception("Task %s %s failed", task.id, task.type)
            async with self.sessionmaker() as db:
                await self._mark_failed(db, task, f"{type(e).__name__}: {e}")

    async def _mark_failed(self, db: AsyncSession, task: Task, error: str, *, retry=True) -> None:
        current = await db.get(Task, task.id)
        await svc.fail(db, current, error, retry=retry)
        await db.commit()


async def run_worker(settings: Settings) -> None:
    worker = Worker(settings)
    worker.install_signal_handlers()
    await worker.run()
