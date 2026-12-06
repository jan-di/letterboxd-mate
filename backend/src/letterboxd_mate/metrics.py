"""Prometheus / OpenMetrics (docs/spec/worker.md#observability).

Two kinds of metrics, both served by the API at `/metrics`:

- **Process metrics** of the API itself (HTTP requests, Python runtime), kept in memory.
- **State metrics** (tasks, worker heartbeat, users, ...) read from the database on every scrape.
  The worker has no port, so this is how it is monitored too, without any coordination between
  the two processes.
"""

from collections.abc import Iterable

from prometheus_client import CollectorRegistry, Counter, Histogram, ProcessCollector
from prometheus_client.core import GaugeMetricFamily, Metric
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession

from .models import (
    Action,
    FilmSet,
    LetterboxdUser,
    Message,
    SetChannel,
    Task,
    User,
    WorkerHeartbeat,
)
from .services.tasks import HEARTBEAT_STALE

TASK_STATUSES = ("pending", "running", "done", "failed")


class HttpMetrics:
    """Request counters of one app instance (own registry: no state shared between instances)."""

    def __init__(self) -> None:
        self.registry = CollectorRegistry()
        ProcessCollector(registry=self.registry)  # process_* (Linux only, silently empty elsewhere)
        self.requests = Counter(
            "mate_http_requests",
            "HTTP requests handled by the API.",
            ["method", "route", "status"],
            registry=self.registry,
        )
        self.duration = Histogram(
            "mate_http_request_duration_seconds",
            "Time to handle an HTTP request.",
            ["method", "route"],
            registry=self.registry,
        )

    def observe(self, method: str, route: str, status: int, seconds: float) -> None:
        self.requests.labels(method, route, str(status)).inc()
        self.duration.labels(method, route).observe(seconds)


def _gauge(name: str, doc: str, labels: list[str] | None = None) -> GaugeMetricFamily:
    return GaugeMetricFamily(name, doc, labels=labels or [])


async def collect_state(db: AsyncSession) -> list[Metric]:
    """The application state as gauges; `mate_db_up` is 0 (and nothing else is emitted) if the
    database cannot be queried."""
    up = _gauge("mate_db_up", "1 if the API can query the database.")
    try:
        await db.execute(text("SELECT 1"))
    except Exception:
        up.add_metric([], 0)
        return [up]
    up.add_metric([], 1)
    families: list[Metric] = [up]

    # Tasks by status (finished ones only as long as they are retained, docs/spec/worker.md).
    tasks = _gauge(
        "mate_tasks", "Tasks in the queue table by queue and status.", ["queue", "status"]
    )
    counts = {
        (q, s): n
        for q, s, n in (
            await db.execute(
                select(Task.queue, Task.status, func.count()).group_by(Task.queue, Task.status)
            )
        ).all()
    }
    for queue in sorted({q for q, _ in counts} | {"default"}):
        for status in TASK_STATUSES:
            tasks.add_metric([queue, status], counts.get((queue, status), 0))
    families.append(tasks)

    lag = _gauge(
        "mate_tasks_oldest_due_age_seconds",
        "Age of the longest-waiting pending task that is already due (0 if none): "
        "the backlog of the worker.",
    )
    lag.add_metric(
        [],
        await db.scalar(
            select(
                func.coalesce(func.extract("epoch", func.now() - func.min(Task.run_at)), 0)
            ).where(Task.status == "pending", Task.run_at <= func.now())
        )
        or 0,
    )
    families.append(lag)

    failed = _gauge(
        "mate_tasks_failed_last_hour", "Tasks that failed for good within the last hour."
    )
    failed.add_metric(
        [],
        await db.scalar(
            select(func.count()).where(
                Task.status == "failed", Task.finished_at >= func.now() - text("interval '1 hour'")
            )
        )
        or 0,
    )
    families.append(failed)

    # Worker heartbeat (docs/spec/worker.md#heartbeat), on the database clock.
    alive = _gauge("mate_worker_up", "1 if the worker's heartbeat is fresh.")
    age = _gauge("mate_worker_heartbeat_age_seconds", "Seconds since the worker's last heartbeat.")
    started = _gauge(
        "mate_worker_start_time_seconds", "Unix time the current or last worker started."
    )
    beat = (
        await db.execute(
            select(
                func.extract("epoch", func.now() - WorkerHeartbeat.last_seen),
                func.extract("epoch", WorkerHeartbeat.started_at),
            )
        )
    ).first()
    if beat is None:
        alive.add_metric([], 0)
    else:
        alive.add_metric([], 1 if beat[0] <= HEARTBEAT_STALE.total_seconds() else 0)
        age.add_metric([], float(beat[0]))
        started.add_metric([], float(beat[1]))
    families += [alive, age, started]

    # Inventory.
    for name, doc, model in (
        ("mate_users", "Registered users.", User),
        ("mate_sets", "Sets.", FilmSet),
        ("mate_letterboxd_users", "Letterboxd users added to Sets.", LetterboxdUser),
        ("mate_messages", "Stored messages (app feed) within retention.", Message),
    ):
        g = _gauge(name, doc)
        g.add_metric([], await db.scalar(select(func.count()).select_from(model)) or 0)
        families.append(g)

    actions = _gauge("mate_actions", "Actions by type and state.", ["type", "enabled"])
    for kind, enabled, n in (
        await db.execute(
            select(Action.type, Action.enabled, func.count()).group_by(Action.type, Action.enabled)
        )
    ).all():
        actions.add_metric([kind, str(enabled).lower()], n)
    families.append(actions)

    channels = _gauge("mate_channels", "External channels by type and state.", ["type", "enabled"])
    for kind, enabled, n in (
        await db.execute(
            select(SetChannel.type, SetChannel.enabled, func.count()).group_by(
                SetChannel.type, SetChannel.enabled
            )
        )
    ).all():
        channels.add_metric([kind, str(enabled).lower()], n)
    families.append(channels)
    return families


class _Snapshot:
    """A collector replaying the in-memory metrics plus a precomputed state snapshot."""

    def __init__(self, http: HttpMetrics, state: list[Metric]) -> None:
        self._http = http
        self._state = state

    def collect(self) -> Iterable[Metric]:
        yield from self._http.registry.collect()
        yield from self._state


def render(http: HttpMetrics, state: list[Metric], accept: str | None) -> tuple[bytes, str]:
    """The exposition body and its content type, negotiated with the scraper's Accept header."""
    from prometheus_client.exposition import choose_encoder

    registry = CollectorRegistry()
    registry.register(_Snapshot(http, state))
    encoder, content_type = choose_encoder(accept)
    return encoder(registry), content_type
