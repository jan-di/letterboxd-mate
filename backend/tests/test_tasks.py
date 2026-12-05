import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select, text

from letterboxd_mate import worker as w
from letterboxd_mate.models import Action, Task, Workspace
from letterboxd_mate.services import tasks as svc


@pytest.fixture
def seen():
    """Registers test handlers; they record the payloads they were called with."""
    calls: list[dict] = []

    @w.handler("test.ok")
    async def ok(db, task, ctx):
        calls.append(task.payload)

    @w.handler("test.boom")
    async def boom(db, task, ctx):
        raise RuntimeError("boom")

    @w.handler("test.slow")
    async def slow(db, task, ctx):
        await asyncio.sleep(5)

    yield calls
    for name in ("test.ok", "test.boom", "test.slow"):
        w.HANDLERS.pop(name, None)


@pytest.fixture
def worker(app, settings, db):
    wk = w.Worker(settings, periodic=[], action_schedules=[])
    yield wk
    # (the app's own engine is closed by the app fixture)


async def all_tasks(db) -> list[Task]:
    db.expire_all()  # see what other sessions committed
    return list((await db.scalars(select(Task).order_by(Task.created_at))).all())


async def test_enqueue_run_and_history(worker, db, seen):
    await svc.enqueue(db, "test.ok", {"n": 1})
    await db.commit()
    assert await worker.run_next() is True
    assert await worker.run_next() is False
    assert seen == [{"n": 1}]
    (t,) = await all_tasks(db)
    assert (t.status, t.attempts, t.error) == ("done", 1, None)
    assert t.started_at and t.finished_at


async def test_dedupe_only_while_open(worker, db, seen):
    assert await svc.enqueue(db, "test.ok", dedupe_key="k") is not None
    assert await svc.enqueue(db, "test.ok", dedupe_key="k") is None
    await db.commit()
    await worker.run_next()
    assert await svc.enqueue(db, "test.ok", dedupe_key="k") is not None


async def test_future_tasks_wait(worker, db, seen):
    await svc.enqueue(db, "test.ok", run_at=datetime.now(UTC) + timedelta(hours=1))
    await db.commit()
    assert await worker.run_next() is False
    due_in = await svc.next_due_in(db)
    assert 3500 < due_in <= 3600
    assert isinstance(due_in, float)  # not a Decimal: the worker adds it to floats
    assert await worker._idle_timeout() <= 60


async def test_failure_retries_with_backoff_then_fails(worker, db, seen):
    await svc.enqueue(db, "test.boom", max_attempts=2)
    await db.commit()
    await worker.run_next()
    (t,) = await all_tasks(db)
    assert (t.status, t.attempts) == ("pending", 1)
    assert "RuntimeError: boom" in t.error
    assert t.run_at > datetime.now(UTC) + timedelta(seconds=20)
    # Make it due again.
    await db.execute(text("UPDATE tasks SET run_at = now()"))
    await db.commit()
    await worker.run_next()
    (t,) = await all_tasks(db)
    assert (t.status, t.attempts) == ("failed", 2)
    assert t.finished_at


async def test_unknown_type_fails_immediately(worker, db):
    await svc.enqueue(db, "nope")
    await db.commit()
    await worker.run_next()
    (t,) = await all_tasks(db)
    assert t.status == "failed" and "Unknown task type" in t.error


async def test_timeout_counts_as_failure(app, settings, db, seen):
    wk = w.Worker(settings.model_copy(update={"task_timeout_seconds": 0}), periodic=[])
    await svc.enqueue(db, "test.slow", max_attempts=1)
    await db.commit()
    await wk.run_next()
    (t,) = await all_tasks(db)
    assert t.status == "failed" and "TimeoutError" in t.error


async def test_handler_effects_roll_back_on_failure(worker, db):
    @w.handler("test.half")
    async def half(session, task, ctx):
        await svc.enqueue(session, "test.ok", dedupe_key="side-effect")
        raise RuntimeError("after side effect")

    try:
        await svc.enqueue(db, "test.half", max_attempts=1)
        await db.commit()
        await worker.run_next()
        assert [t.type for t in await all_tasks(db)] == ["test.half"]
    finally:
        w.HANDLERS.pop("test.half")


async def test_recover_interrupted(db):
    await svc.enqueue(db, "a", max_attempts=3)
    await svc.enqueue(db, "b", max_attempts=1)
    await db.commit()
    await svc.claim(db)
    await svc.claim(db)
    await db.commit()
    assert await svc.recover_interrupted(db) == 2
    await db.commit()
    by_type = {t.type: t for t in await all_tasks(db)}
    assert by_type["a"].status == "pending"  # attempts left
    assert by_type["b"].status == "failed"  # none left
    assert "Interrupted" in by_type["b"].error


async def test_throttle_spaces_tasks_of_one_key(worker, db, seen, monkeypatch):
    monkeypatch.setitem(w.QUEUES, "tg", w.QueueConfig(min_interval=timedelta(seconds=30)))
    for key in ("chat1", "chat1", "chat2"):
        await svc.enqueue(db, "test.ok", queue="tg", throttle_key=key)
    await db.commit()
    assert await worker.run_next() is True  # chat1
    assert await worker.run_next() is True  # chat2 is not delayed by chat1
    assert await worker.run_next() is False  # second chat1 has to wait
    assert 0 < min(worker._cooling.values()) - asyncio.get_running_loop().time() <= 30
    worker._cooling.clear()  # window over
    assert await worker.run_next() is True


async def test_scheduler_periodic_and_dedupe(worker, db, seen):
    worker.periodic = [w.Periodic("test.ok", timedelta(hours=1))]
    await worker.schedule_once()
    await worker.schedule_once()
    assert len(await all_tasks(db)) == 1  # open task: not enqueued twice
    await worker.run_next()
    await worker.schedule_once()
    assert len(await all_tasks(db)) == 1  # finished within the interval: not due
    await db.execute(text("UPDATE tasks SET created_at = now() - interval '2 hours'"))
    await db.commit()
    await worker.schedule_once()
    assert len(await all_tasks(db)) == 2


async def test_scheduler_action_runs(worker, db, seen):
    ws = Workspace(name="W")
    db.add(ws)
    await db.flush()
    on = Action(workspace_id=ws.id, type="activity", activity_types=[])
    off = Action(workspace_id=ws.id, type="activity", activity_types=[], enabled=False)
    other = Action(workspace_id=ws.id, type="track_dynamic_list", sort="popularity", list_limit=5)
    db.add_all([on, off, other])
    await db.commit()
    on_id = str(on.id)
    worker.action_schedules = [w.ActionSchedule("activity", "test.ok", timedelta(minutes=2))]

    await worker.schedule_once()
    await worker.schedule_once()
    (t,) = await all_tasks(db)
    assert t.payload == {"action_id": on_id}  # only the enabled action of that type
    await worker.run_next()
    assert seen == [{"action_id": on_id}]
    await worker.schedule_once()
    assert len(await all_tasks(db)) == 1  # ran less than 2 minutes ago


async def test_purge_removes_only_old_finished_tasks(worker, db, seen):
    for _ in range(3):
        await svc.enqueue(db, "test.ok")
    await db.commit()
    await worker.run_next()
    await worker.run_next()
    await db.execute(
        text("UPDATE tasks SET finished_at = now() - interval '31 days' WHERE status = 'done'")
    )
    await db.execute(
        text(
            "UPDATE tasks SET finished_at = now() - interval '2 days'"
            " WHERE id = (SELECT id FROM tasks WHERE status = 'done' LIMIT 1)"
        )
    )
    await db.commit()
    assert await svc.purge(db, timedelta(days=30)) == 1
    await db.commit()
    assert sorted(t.status for t in await all_tasks(db)) == ["done", "pending"]


async def test_purge_handler_is_scheduled(worker, db):
    worker.periodic = w.PERIODIC
    await worker.schedule_once()
    assert {t.type for t in await all_tasks(db)} == {
        "housekeeping.purge_tasks",
        "housekeeping.purge_messages",
        "housekeeping.purge_activity",
    }
    for _ in range(3):
        await worker.run_next()
    assert {t.status for t in await all_tasks(db)} == {"done"}


async def test_second_worker_is_refused(settings, app):
    first, second = w.Worker(settings), w.Worker(settings)
    async with first._exclusive():
        with pytest.raises(w.WorkerAlreadyRunning):
            async with second._exclusive():
                pass
    async with second._exclusive():  # lock released with the first worker
        pass


async def test_notify_wakes_worker(worker, db):
    async with worker._exclusive():
        worker._wake.clear()
        await svc.enqueue(db, "test.ok")
        assert not worker._wake.is_set()  # delivered on commit, not before
        await db.commit()
        await asyncio.wait_for(worker._wake.wait(), 2)


async def test_worker_runs_end_to_end(worker, db, seen):
    runner = asyncio.create_task(worker.run())
    try:
        await asyncio.sleep(0.5)  # started and idle
        await svc.enqueue(db, "test.ok", {"x": 1})
        await db.commit()
        for _ in range(50):
            if seen:
                break
            await asyncio.sleep(0.1)
        assert seen == [{"x": 1}]
    finally:
        worker.request_stop()
        await asyncio.wait_for(runner, 5)


async def test_heartbeat(worker, db, seen):
    assert await svc.worker_state(db) == (None, False)
    await worker.heartbeat()
    row, alive = await svc.worker_state(db)
    assert alive and row.current_task is None and row.started_at == worker.started_at

    await svc.enqueue(db, "test.slow", max_attempts=1)
    await db.commit()
    task = asyncio.create_task(worker.run_next())
    await asyncio.sleep(0.3)
    assert worker.current_task == "test.slow"  # what the next beat reports
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    assert worker.current_task is None

    await db.execute(text("UPDATE worker_heartbeat SET last_seen = now() - interval '61 seconds'"))
    await db.commit()
    db.expire_all()
    assert (await svc.worker_state(db))[1] is False
    await worker.heartbeat()  # a new beat revives it, in the same single row
    assert (await svc.worker_state(db))[1] is True


async def test_scheduler_loop_beats(worker, db):
    worker.scheduler_interval = 0.1
    async with worker._exclusive():
        loop = asyncio.create_task(worker._scheduler_loop())
        await asyncio.sleep(0.5)
        worker.request_stop()
        await asyncio.wait_for(loop, 2)
    assert (await svc.worker_state(db))[1] is True
