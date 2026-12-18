"""The activity action (docs/spec/actions.md#activity) with a fake Letterboxd."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text
from test_tracking import (
    FakeLetterboxd,
    add_list_action,
    make_set,
    messages_of,
)

from letterboxd_mate import worker as w
from letterboxd_mate.letterboxd import ActivityItem, FilmStatistics, NotFound, Unavailable
from letterboxd_mate.models import (
    Action,
    ActionUserState,
    LetterboxdActivity,
    LetterboxdActivitySync,
    Task,
)
from letterboxd_mate.services import activity, activity_cache

T0 = datetime(2026, 1, 1, 10, 0, tzinfo=UTC)


def at(minutes: int) -> str:
    return (T0 + timedelta(minutes=minutes)).isoformat().replace("+00:00", "Z")


def film(i: str, **extra) -> dict:
    return {"id": i, "name": f"Film {i}", "releaseYear": 1999, **extra}


def like(minute: int, film_id: str) -> dict:
    return {"type": "FilmLikeActivity", "whenCreated": at(minute), "film": film(film_id)}


def watchlist(minute: int, film_id: str) -> dict:
    return {"type": "WatchlistActivity", "whenCreated": at(minute), "film": film(film_id)}


def rating(minute: int, film_id: str, stars: float) -> dict:
    return {**like(minute, film_id), "type": "FilmRatingActivity", "rating": stars}


def diary(minute: int, film_id: str, **entry) -> dict:
    return {
        "type": "DiaryEntryActivity",
        "whenCreated": at(minute),
        "member": {"pronoun": {"subjectPronoun": "she", "possessiveAdjective": "her"}},
        "diaryEntry": {"film": film(film_id), **entry},
    }


class FakeActivityLetterboxd(FakeLetterboxd):
    def __init__(self):
        super().__init__()
        self.activity: dict[str, list[dict]] = {}  # member -> newest first
        self.stats_fail = False

    async def member_activity(self, member_id, *, since=None, limit=100):
        self.calls.append(("member_activity", member_id, since, limit))
        if member_id in self.private:
            raise NotFound("private")
        items = [ActivityItem.model_validate(i) for i in self.activity.get(member_id, [])]
        items.sort(key=lambda i: i.when_created, reverse=True)
        out = []
        for item in items:
            if since is not None and item.when_created < since:
                break
            out.append(item)
        return out[:limit]

    async def film_statistics(self, film_id):
        self.calls.append(("film_statistics", film_id))
        if self.stats_fail:
            raise Unavailable("down")
        return FilmStatistics.model_validate(
            {
                "rating": 3.5,
                "counts": {"watches": 1200, "likes": 300, "reviews": 40},
                "ratingsHistogram": [{"count": 1}, {"count": 5}],
            }
        )


@pytest.fixture
async def db(app):
    """Like the shared fixture, but objects stay readable after a commit."""
    async with app.state.sessionmaker() as session:
        session.sync_session.expire_on_commit = False
        yield session


@pytest.fixture
def lb() -> FakeActivityLetterboxd:
    fake = FakeActivityLetterboxd()
    fake.lists["L1"] = {"name": "Top films", "version": "1", "films": ["a", "b", "c"]}
    return fake


async def add_activity_action(
    db, ws, types=("diary", "review", "watchlist", "like", "rating"), **kw
):
    action = Action(set_id=ws.id, type="activity", activity_types=list(types), **kw)
    db.add(action)
    await db.flush()
    return action


async def age_sync(db):
    """Let the shared window of the activity fetching pass."""
    await db.execute(
        text("UPDATE letterboxd_activity_sync SET fetched_at = fetched_at - interval '1h'")
    )
    await db.commit()
    # (a real run has a fresh session; this one remembers objects across commits)
    sync_rows = select(LetterboxdActivitySync).execution_options(populate_existing=True)
    await db.scalars(sync_rows)


async def run(db, lb, action) -> int:
    n = await activity.run(db, lb, action.id)
    await db.commit()
    await age_sync(db)
    return n


async def test_first_run_is_only_a_baseline_then_new_activity_is_announced_oldest_first(db, lb):
    ws = await make_set(db)
    action = await add_activity_action(db, ws)
    lb.activity["U1"] = [like(0, "old")]
    await db.commit()

    assert await run(db, lb, action) == 0  # the past is not announced
    assert await messages_of(db, ws) == []

    lb.activity["U1"] += [watchlist(5, "w"), like(3, "l")]
    assert await run(db, lb, action) == 2
    msgs = await messages_of(db, ws)
    assert [(m.payload["kind"], m.payload["film"]["id"]) for m in msgs] == [
        ("like", "l"),
        ("watchlist", "w"),
    ]
    assert msgs[0].type == "activity" and msgs[0].version == 1
    assert msgs[0].payload["user"]["display_name"] == "User U1"
    assert msgs[0].payload["film"]["url"] == "https://boxd.it/l"

    assert await run(db, lb, action) == 0  # nothing new: silent
    assert len(await messages_of(db, ws)) == 2


async def test_forced_run_announces_the_last_seven_days_as_test(db, lb):
    ws = await make_set(db)
    action = await add_activity_action(db, ws, types=("like",))
    now = datetime.now(UTC)

    def ago(days: float, film_id: str) -> dict:
        when = (now - timedelta(days=days)).isoformat().replace("+00:00", "Z")
        return {**like(0, film_id), "whenCreated": when}

    lb.activity["U1"] = [ago(1, "new"), ago(3, "mid"), ago(10, "old")]
    await db.commit()

    # The user is not known yet: a normal run is a baseline, a test run is not.
    n = await activity.run(db, lb, action.id, force=True)
    await db.commit()
    assert n == 2
    msgs = await messages_of(db, ws)
    assert [(m.payload["film"]["id"], m.test) for m in msgs] == [("mid", True), ("new", True)]

    # The state moved as usual: the next normal run announces nothing, and the test can repeat.
    await age_sync(db)
    assert await run(db, lb, action) == 0
    assert await activity.run(db, lb, action.id, force=True) == 2
    await db.commit()
    assert len(await messages_of(db, ws)) == 4


async def test_only_selected_types_but_state_moves_over_all(db, lb):
    ws = await make_set(db)
    action = await add_activity_action(db, ws, types=("like",))
    lb.activity["U1"] = []
    await db.commit()
    await run(db, lb, action)

    lb.activity["U1"] = [watchlist(1, "w"), like(2, "l")]
    assert await run(db, lb, action) == 1
    assert [m.payload["kind"] for m in await messages_of(db, ws)] == ["like"]

    # selecting watchlists later does not announce the past
    action.activity_types = ["like", "watchlist"]
    await db.commit()
    assert await run(db, lb, action) == 0


async def test_diary_message_carries_the_log_details_and_statistics(db, lb):
    ws = await make_set(db)
    action = await add_activity_action(db, ws)
    lb.activity["U1"] = []
    await db.commit()
    await run(db, lb, action)

    lb.activity["U1"] = [
        diary(
            1,
            "f",
            film=film("f", directors=[{"name": "Michael Mann"}], poster=None),
            rating=4.5,
            like=True,
            diaryDetails={"rewatch": True},
            review={"text": "<p>Tense.</p>", "containsSpoilers": True},
            tags2=[{"displayTag": "noir"}],
        )
    ]
    assert await run(db, lb, action) == 1
    (m,) = await messages_of(db, ws)
    p = m.payload
    assert p["kind"] == "diary" and p["when"].startswith("2026-01-01T10:01")
    assert (p["rating"], p["liked"], p["rewatch"], p["tags"]) == (4.5, True, True, ["noir"])
    assert p["pronoun"] == {"subject": "she", "possessive": "her"}
    assert p["review"] == {"text": "Tense.", "html": "Tense.", "spoilers": True}
    assert p["film"]["directors"] == ["Michael Mann"]
    assert (p["film"]["rating"], p["film"]["watches"], p["film"]["histogram"]) == (
        3.5,
        1200,
        [1, 5],
    )
    assert p["ranks"] == []


async def test_rating_activity_has_its_stars(db, lb):
    ws = await make_set(db)
    action = await add_activity_action(db, ws)
    await db.commit()
    await run(db, lb, action)
    lb.activity["U1"] = [rating(1, "r", 3.5)]
    await run(db, lb, action)
    (m,) = await messages_of(db, ws)
    assert (m.payload["kind"], m.payload["rating"]) == ("rating", 3.5)


async def test_message_is_written_without_statistics_if_they_fail(db, lb):
    ws = await make_set(db)
    action = await add_activity_action(db, ws)
    await db.commit()
    await run(db, lb, action)
    lb.stats_fail = True
    lb.activity["U1"] = [like(1, "l")]
    assert await run(db, lb, action) == 1
    (m,) = await messages_of(db, ws)
    assert "watches" not in m.payload["film"] and "histogram" not in m.payload["film"]


async def test_sets_share_the_fetching(db, lb):
    wss = [await make_set(db, f"ws{i}") for i in range(3)]
    actions = [await add_activity_action(db, ws) for ws in wss]
    await db.commit()
    for a in actions:  # baselines, all within one window
        await activity.run(db, lb, a.id)
    await db.commit()
    assert lb.count("member_activity") == 1

    await age_sync(db)
    lb.activity["U1"] = [like(1, "l")]
    lb.calls.clear()
    for a in actions:
        assert await activity.run(db, lb, a.id) == 1
    await db.commit()
    assert lb.count("member_activity") == 1  # one fetch for all three
    assert lb.count("film_statistics") == 1  # and one statistics request
    for ws in wss:
        assert len(await messages_of(db, ws)) == 1


async def test_following_runs_fetch_only_what_is_newer(db, lb):
    ws = await make_set(db)
    action = await add_activity_action(db, ws)
    lb.activity["U1"] = [like(1, "x"), like(2, "y")]
    await db.commit()
    await run(db, lb, action)
    await run(db, lb, action)
    first, second = [c for c in lb.calls if c[0] == "member_activity"]
    assert first[2] is None and first[3] == 1  # a first look: just the newest item
    assert second[2] == T0 + timedelta(minutes=2)  # then only since the newest known item


async def test_ranks_of_tracked_lists_are_added_to_diary_and_review_only(db, lb):
    ws = await make_set(db)
    action = await add_activity_action(db, ws)
    await add_list_action(db, ws, show_rank=True)
    await add_list_action(db, ws, show_rank=False, list_id="L2")
    off = await add_list_action(db, ws, show_rank=True, list_id="L3", enabled=False)
    lb.lists["L2"] = {"name": "Other", "version": "1", "films": ["b"]}
    lb.lists["L3"] = {"name": "Disabled", "version": "1", "films": ["b"]}
    assert off.enabled is False
    await db.commit()
    await run(db, lb, action)

    lb.activity["U1"] = [diary(1, "b"), diary(2, "zzz"), like(3, "b")]
    assert await run(db, lb, action) == 3
    msgs = {m.payload["film"]["id"] + m.payload["kind"]: m for m in await messages_of(db, ws)}
    assert msgs["bdiary"].payload["ranks"] == [
        {
            "source": {"kind": "list", "name": "Top films", "url": "https://boxd.it/L1"},
            "rank": 2,
        }
    ]
    assert msgs["zzzdiary"].payload["ranks"] == []  # not on the list
    assert msgs["blike"].payload["ranks"] == []  # only diary and review


async def test_ranks_of_dynamic_lists(db, lb):
    from test_tracking import add_dynamic_action

    ws = await make_set(db)
    action = await add_activity_action(db, ws)
    await add_dynamic_action(db, ws, limit=3, show_rank=True)
    lb.order["FilmPopularity"] = ["a", "b", "c", "d"]
    await db.commit()
    await run(db, lb, action)
    lb.activity["U1"] = [diary(1, "c"), diary(2, "d")]
    await run(db, lb, action)
    msgs = await messages_of(db, ws)
    c, d = msgs
    assert c.payload["ranks"][0]["rank"] == 3
    assert c.payload["ranks"][0]["source"]["sort"] == "popularity"
    assert d.payload["ranks"] == []  # beyond the limit


async def test_unreadable_user_is_skipped_and_restriction_applies(db, lb):
    ws = await make_set(db, users=("U1", "U2"))
    action = await add_activity_action(db, ws)
    lb.private.add("U1")
    await db.commit()
    await run(db, lb, action)
    lb.activity["U2"] = [like(1, "l")]
    n = await run(db, lb, action)
    assert n == 1
    msgs = [m for m in await messages_of(db, ws) if m.type == "activity"]
    assert msgs[0].payload["user"]["id"] == "U2"
    states = {s.letterboxd_id for s in await db.scalars(select(ActionUserState))}
    assert states == {"U2"}


async def test_disabled_action_does_nothing(db, lb):
    ws = await make_set(db)
    action = await add_activity_action(db, ws, enabled=False)
    await db.commit()
    assert await activity.run(db, lb, action.id) == 0
    assert lb.calls == []


async def test_messages_of_one_run_keep_their_order_in_the_feed(db, lb):
    ws = await make_set(db)
    action = await add_activity_action(db, ws)
    await db.commit()
    await run(db, lb, action)
    lb.activity["U1"] = [like(i, f"f{i}") for i in range(1, 8)]
    await run(db, lb, action)
    from letterboxd_mate.services import messages

    page, _ = await messages.feed(db, ws.id, limit=20)
    assert [m.payload["film"]["id"] for m in page] == [f"f{i}" for i in range(7, 0, -1)]


async def test_scheduler_runs_activity_every_two_minutes_and_old_items_are_purged(
    settings, app, db, lb
):
    ws = await make_set(db)
    await add_activity_action(db, ws)
    old = datetime.now(UTC) - timedelta(days=8)
    db.add(
        LetterboxdActivity(
            member_id="U1",
            when_created=old,
            type="like",
            film_id="x",
            data=activity_cache.ActivityData(
                film=activity_cache.FilmData(id="x", name="X")
            ).model_dump(mode="json"),
        )
    )
    await db.commit()
    ws_id = ws.id

    worker = w.Worker(settings, periodic=[])
    worker.ctx.letterboxd = lb  # type: ignore[assignment]
    await worker.schedule_once()
    (task,) = await db.scalars(select(Task))
    assert task.type == "action.activity.run"
    await worker.run_next()
    assert len(await messages_of(db, SimpleNamespace(id=ws_id))) == 0  # baseline

    await db.execute(text("UPDATE tasks SET created_at = now() - interval '3 minutes'"))
    await db.commit()
    await worker.schedule_once()
    assert len(list(await db.scalars(select(Task).execution_options(populate_existing=True)))) == 2

    assert await activity_cache.purge(db, activity_cache.ACTIVITY_RETENTION) == 1


async def test_logging_the_tracked_next_unwatched_film_queues_the_track_run(db, lb):
    from letterboxd_mate.services import tracking

    ws = await make_set(db)
    track = await add_list_action(db, ws)
    action = await add_activity_action(db, ws, types=("like",))  # diary not even selected
    lb.activity["U1"] = []
    await db.commit()
    await tracking.run(db, lb, track.id)  # announces "a" as U1's next unwatched film
    await db.commit()
    await run(db, lb, action)  # baseline

    # logging another film than the tracked one changes nothing
    lb.activity["U1"] = [diary(1, "zzz")]
    await run(db, lb, action)
    assert (await db.scalars(select(Task).where(Task.type.like("action.track%")))).first() is None

    lb.watched["U1"] = {"a"}
    lb.activity["U1"] = [diary(2, "a"), diary(1, "zzz")]
    await run(db, lb, action)
    task = (await db.scalars(select(Task).where(Task.type.like("action.track%")))).one()
    assert task.payload == {"action_id": str(track.id)}

    # the stale shared answer is gone: the run sees the change at once
    assert await tracking.run(db, lb, track.id) == 1


async def test_marking_a_film_as_watched_also_queues_the_track_run(db, lb):
    from letterboxd_mate.services import tracking

    ws = await make_set(db)
    track = await add_list_action(db, ws)
    action = await add_activity_action(db, ws, types=())  # announces nothing
    lb.activity["U1"] = []
    await db.commit()
    await tracking.run(db, lb, track.id)
    await db.commit()
    await run(db, lb, action)  # baseline

    lb.watched["U1"] = {"a"}
    lb.activity["U1"] = [{"type": "FilmWatchActivity", "whenCreated": at(1), "film": film("a")}]
    await run(db, lb, action)
    task = (await db.scalars(select(Task).where(Task.type.like("action.track%")))).one()
    assert task.payload == {"action_id": str(track.id)}
    assert await tracking.run(db, lb, track.id) == 1


async def test_watching_a_film_retracks_the_actions_of_the_users_other_sets(db, lb):
    from letterboxd_mate.services import tracking

    ws_a = await make_set(db, "A")
    ws_b = await make_set(db, "B")
    track_b = await add_list_action(db, ws_b)  # only set B tracks the list
    action = await add_activity_action(db, ws_a, types=())  # only set A has an Activity action
    lb.activity["U1"] = []
    await db.commit()
    await tracking.run(db, lb, track_b.id)
    await db.commit()
    await run(db, lb, action)  # baseline

    lb.watched["U1"] = {"a"}
    lb.activity["U1"] = [diary(1, "a")]
    await run(db, lb, action)
    task = (await db.scalars(select(Task).where(Task.type.like("action.track%")))).one()
    assert task.payload == {"action_id": str(track_b.id)}
