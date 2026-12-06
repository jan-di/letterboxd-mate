"""Next unwatched tracking (docs/spec/actions.md#next-unwatched-tracking) with a fake Letterboxd."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text

from letterboxd_mate import worker as w
from letterboxd_mate.letterboxd import (
    FilmStatistics,
    FilmSummary,
    ListSummary,
    MemberSummary,
    NotFound,
)
from letterboxd_mate.messaging import channels
from letterboxd_mate.models import (
    Action,
    ActionLetterboxdUser,
    ActionUserState,
    FilmSet,
    LetterboxdList,
    LetterboxdUser,
    Message,
    SetLetterboxdUser,
    Task,
)
from letterboxd_mate.services import tracking


class FakeLetterboxd:
    """Just enough of the client; counts the calls so sharing can be asserted."""

    def __init__(self):
        self.lists: dict[str, dict] = {}  # id -> {"name", "version", "films": [ids]}
        self.order: dict[str, list[str]] = {}  # Letterboxd sort -> film ids
        self.watched: dict[str, set[str]] = {}  # member id -> film ids
        self.private: set[str] = set()
        self.calls: list[tuple] = []

    def count(self, name: str) -> int:
        return sum(1 for c in self.calls if c[0] == name)

    @staticmethod
    def _film(i: str) -> FilmSummary:
        return FilmSummary(
            id=i, name=f"Film {i}", releaseYear=2000, directors=[{"name": f"Director {i}"}]
        )

    def _filter(self, ids, unwatched_by, limit):
        if unwatched_by:
            if unwatched_by in self.private:
                raise NotFound("private")
            ids = [i for i in ids if i not in self.watched.get(unwatched_by, set())]
        return [self._film(i) for i in (ids if limit is None else ids[:limit])]

    async def get_list(self, list_id):
        self.calls.append(("get_list", list_id))
        entry = self.lists[list_id]
        owner = MemberSummary(id="o", username="owner", displayName="Owner")
        return ListSummary(
            id=list_id,
            name=entry["name"],
            filmCount=len(entry["films"]),
            owner=owner,
            version=entry["version"],
        )

    async def list_films(self, list_id, *, unwatched_by=None, limit=None):
        self.calls.append(("list_films", list_id, unwatched_by, limit))
        return self._filter(self.lists[list_id]["films"], unwatched_by, limit)

    async def films(self, sort, *, unwatched_by=None, limit=None):
        self.calls.append(("films", sort, unwatched_by, limit))
        ids = self.order[sort]
        if not unwatched_by:
            return self._filter(ids, None, limit)
        return self._filter(ids, unwatched_by, limit)

    async def get_film(self, film_id):
        self.calls.append(("get_film", film_id))
        return self._film(film_id)

    async def film_statistics(self, film_id):
        self.calls.append(("film_statistics", film_id))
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
def lb() -> FakeLetterboxd:
    fake = FakeLetterboxd()
    fake.lists["L1"] = {"name": "Top films", "version": "1", "films": ["a", "b", "c", "d"]}
    fake.order["FilmPopularity"] = ["a", "b", "c", "d", "e"]
    return fake


async def make_set(db, name="W", users=("U1",)) -> FilmSet:
    ws = FilmSet(name=name)
    db.add(ws)
    await db.flush()
    for u in users:
        if await db.get(LetterboxdUser, u) is None:
            db.add(
                LetterboxdUser(
                    id=u,
                    username=u.lower(),
                    display_name=f"User {u}",
                    fetched_at=datetime.now(UTC),
                )
            )
            await db.flush()
        db.add(SetLetterboxdUser(set_id=ws.id, letterboxd_id=u))
    return ws


async def add_list_action(db, ws, list_id="L1", **kw) -> Action:
    if await db.get(LetterboxdList, list_id) is None:
        db.add(
            LetterboxdList(
                id=list_id,
                name="old name",
                owner_username="o",
                owner_display_name="O",
                film_count=0,
                fetched_at=datetime.now(UTC) - timedelta(days=2),
            )
        )
        await db.flush()
    action = Action(
        set_id=ws.id,
        type="track_list",
        list_id=list_id,
        track_next_unwatched=kw.pop("track_next_unwatched", True),
        **kw,
    )
    db.add(action)
    await db.flush()
    return action


async def add_dynamic_action(db, ws, limit=3, **kw) -> Action:
    action = Action(
        set_id=ws.id,
        type="track_dynamic_list",
        sort="popularity",
        list_limit=limit,
        track_next_unwatched=True,
        **kw,
    )
    db.add(action)
    await db.flush()
    return action


async def age_window(db):
    """Let the shared fetching window pass (as if the next hourly run came)."""
    await db.execute(
        text("UPDATE letterboxd_unwatched SET fetched_at = fetched_at - interval '1h'")
    )
    await db.execute(text("UPDATE letterboxd_lists SET fetched_at = fetched_at - interval '1h'"))
    await db.execute(
        text("UPDATE letterboxd_rankings SET fetched_at = fetched_at - interval '5min'")
    )
    await db.commit()


async def messages_of(db, ws) -> list[Message]:
    return list(
        await db.scalars(
            select(Message)
            .where(Message.set_id == ws.id)
            .order_by(Message.created_at, Message.payload["user"]["id"].astext)
            .execution_options(populate_existing=True)
        )
    )


async def test_first_run_announces_each_user_with_rank(db, lb):
    ws = await make_set(db, users=("U1", "U2"))
    action = await add_list_action(db, ws)
    lb.watched["U1"] = {"a"}
    await db.commit()

    assert await tracking.run(db, lb, action.id) == 2
    await db.commit()

    msgs = {m.payload["user"]["id"]: m for m in await messages_of(db, ws)}
    m1, m2 = msgs["U1"], msgs["U2"]
    assert (m1.type, m1.version, m1.action_id) == ("next_unwatched", 1, action.id)
    assert m1.payload["film"]["name"] == "Film b" and m1.payload["rank"] == 2
    # The film comes with what a message shows about it: directors and statistics.
    assert m1.payload["film"]["directors"] == ["Director b"]
    assert m1.payload["film"]["watches"] == 1200 and m1.payload["film"]["histogram"] == [1, 5]
    assert m1.payload["source"] == {
        "kind": "list",
        "name": "Top films",
        "url": "https://boxd.it/L1",
    }
    assert m1.payload["user"]["display_name"] == "User U1"
    assert m2.payload["film"]["id"] == "a" and m2.payload["rank"] == 1


async def test_unchanged_run_is_silent_and_a_change_is_seen_next_run(db, lb):
    ws = await make_set(db)
    action = await add_list_action(db, ws)
    await db.commit()
    assert await tracking.run(db, lb, action.id) == 1
    await db.commit()

    await age_window(db)
    assert await tracking.run(db, lb, action.id) == 0  # same film, same rank
    await db.commit()

    lb.watched["U1"] = {"a", "b"}  # the user watched two films; no cache may hide that
    await age_window(db)
    assert await tracking.run(db, lb, action.id) == 1
    await db.commit()
    last = (await messages_of(db, ws))[-1]
    assert (last.payload["film"]["id"], last.payload["rank"]) == ("c", 3)


async def test_forced_run_announces_again_and_marks_the_messages_as_test(db, lb):
    ws = await make_set(db)
    action = await add_list_action(db, ws)
    await db.commit()
    assert await tracking.run(db, lb, action.id) == 1
    await db.commit()
    assert await tracking.run(db, lb, action.id) == 0  # nothing changed: silent

    assert await tracking.run(db, lb, action.id, force=True) == 1
    await db.commit()
    first, again = await messages_of(db, ws)
    assert (first.test, again.test) == (False, True)
    assert again.payload == first.payload | {}


async def test_rank_change_alone_is_announced(db, lb):
    ws = await make_set(db)
    action = await add_list_action(db, ws)
    await db.commit()
    await tracking.run(db, lb, action.id)
    await db.commit()

    lb.lists["L1"] = {"name": "Top films", "version": "2", "films": ["x", "a", "b", "c", "d"]}
    lb.watched["U1"] = {"x"}
    await age_window(db)
    assert await tracking.run(db, lb, action.id) == 1  # still film a, now rank 2
    await db.commit()
    assert (await messages_of(db, ws))[-1].payload["rank"] == 2


async def test_done_when_everything_is_watched(db, lb):
    ws = await make_set(db)
    action = await add_list_action(db, ws)
    lb.watched["U1"] = {"a", "b", "c", "d"}
    await db.commit()
    assert await tracking.run(db, lb, action.id) == 1
    await db.commit()
    (m,) = await messages_of(db, ws)
    assert "film" not in m.payload and "rank" not in m.payload
    await age_window(db)
    assert await tracking.run(db, lb, action.id) == 0  # done stays quiet


async def test_list_ranking_is_refetched_only_when_the_version_changes(db, lb):
    ws = await make_set(db)
    action = await add_list_action(db, ws)
    await db.commit()
    await tracking.run(db, lb, action.id)
    await db.commit()
    assert lb.count("list_films") == 2  # the ranking and U1's unwatched film

    for _ in range(2):
        await age_window(db)
        await tracking.run(db, lb, action.id)
        await db.commit()
    ranking_calls = [c for c in lb.calls if c[0] == "list_films" and c[2] is None]
    assert len(ranking_calls) == 1  # version unchanged: reused
    assert lb.count("get_list") == 3  # the cheap header is asked every run

    lb.lists["L1"]["version"] = "2"
    await age_window(db)
    await tracking.run(db, lb, action.id)
    await db.commit()
    assert len([c for c in lb.calls if c[0] == "list_films" and c[2] is None]) == 2


async def test_sets_share_fetching(db, lb):
    ws1 = await make_set(db, "one")
    ws2 = await make_set(db, "two")
    ws3 = await make_set(db, "three")
    actions = [await add_list_action(db, ws) for ws in (ws1, ws2, ws3)]
    await db.commit()

    for action in actions:
        assert await tracking.run(db, lb, action.id) == 1
    await db.commit()

    assert lb.count("get_list") == 1
    assert len([c for c in lb.calls if c[0] == "list_films" and c[2] is None]) == 1
    assert len([c for c in lb.calls if c[0] == "list_films" and c[2] == "U1"]) == 1
    assert lb.count("get_film") == 0  # came along with the list
    for ws in (ws1, ws2, ws3):
        assert len(await messages_of(db, ws)) == 1  # every set still gets its message


async def test_change_missing_from_the_ranking_refetches_it_once(db, lb):
    ws = await make_set(db)
    action = await add_list_action(db, ws)
    await db.commit()
    await tracking.run(db, lb, action.id)
    await db.commit()

    # The list gained a film at the top and the version did not tell us (stale header).
    lb.lists["L1"]["films"] = ["new", "a", "b", "c", "d"]
    lb.watched["U1"] = {"new", "a", "b", "c", "d"} - {"new"}
    await db.execute(
        text("UPDATE letterboxd_unwatched SET fetched_at = fetched_at - interval '1h'")
    )
    await db.execute(text("UPDATE letterboxd_rankings SET fetched_at = fetched_at - interval '1h'"))
    await db.commit()
    await tracking.run(db, lb, action.id)
    await db.commit()
    assert (await messages_of(db, ws))[-1].payload["film"]["id"] == "new"
    assert (await messages_of(db, ws))[-1].payload["rank"] == 1


async def test_dynamic_list_rank_and_limit(db, lb):
    ws = await make_set(db)
    action = await add_dynamic_action(db, ws, limit=3)
    lb.watched["U1"] = {"a"}
    await db.commit()
    assert await tracking.run(db, lb, action.id) == 1
    await db.commit()
    (m,) = await messages_of(db, ws)
    assert (m.payload["film"]["id"], m.payload["rank"]) == ("b", 2)
    assert m.payload["source"] == {
        "kind": "dynamic_list",
        "sort": "popularity",
        "limit": 3,
        "url": "https://letterboxd.com/films/popular",
    }

    lb.watched["U1"] = {"a", "b", "c"}  # everything within the top 3; d is beyond the limit
    await age_window(db)
    assert await tracking.run(db, lb, action.id) == 1
    await db.commit()
    assert "film" not in (await messages_of(db, ws))[-1].payload


async def test_dynamic_ranking_is_shared_by_limit_and_users(db, lb):
    ws1 = await make_set(db, "one", users=("U1", "U2"))
    ws2 = await make_set(db, "two", users=("U1",))
    a1 = await add_dynamic_action(db, ws1)
    a2 = await add_dynamic_action(db, ws2)
    await db.commit()
    await tracking.run(db, lb, a1.id)
    await tracking.run(db, lb, a2.id)
    await db.commit()
    assert len([c for c in lb.calls if c[0] == "films" and c[2] is None]) == 1
    assert len([c for c in lb.calls if c[0] == "films" and c[2] == "U1"]) == 1


async def test_unreadable_user_is_skipped_not_fatal(db, lb):
    ws = await make_set(db, users=("U1", "U2"))
    action = await add_list_action(db, ws)
    lb.private.add("U1")
    await db.commit()
    assert await tracking.run(db, lb, action.id) == 1
    await db.commit()
    (m,) = [m for m in await messages_of(db, ws) if m.type == "next_unwatched"]
    assert m.payload["user"]["id"] == "U2"
    await db.refresh(action)
    assert action.last_ok is False and "private" in (action.last_error or "")
    assert action.last_attempt_at is not None
    # the failure is not sent to the channels
    assert [m.type for m in await messages_of(db, ws)] == ["next_unwatched"]


async def test_successful_run_records_ok(db, lb):
    ws = await make_set(db)
    action = await add_list_action(db, ws)
    await db.commit()
    await tracking.run(db, lb, action.id)
    await db.commit()
    await db.refresh(action)
    assert action.last_ok is True and action.last_error is None


async def test_restricted_action_only_uses_its_users(db, lb):
    ws = await make_set(db, users=("U1", "U2"))
    action = await add_list_action(db, ws, users_restricted=True)
    db.add(ActionLetterboxdUser(action_id=action.id, letterboxd_id="U2"))
    await db.commit()
    await tracking.run(db, lb, action.id)
    await db.commit()
    assert [m.payload["user"]["id"] for m in await messages_of(db, ws)] == ["U2"]


async def test_nothing_happens_when_off(db, lb):
    ws = await make_set(db)
    disabled = await add_list_action(db, ws, enabled=False)
    no_track = await add_list_action(db, ws, track_next_unwatched=False)
    await db.commit()
    assert await tracking.run(db, lb, disabled.id) == 0
    assert await tracking.run(db, lb, no_track.id) == 0
    assert lb.calls == []


async def test_failed_run_keeps_neither_state_nor_messages(db, lb):
    ws = await make_set(db)
    ws_id = ws.id
    action = await add_list_action(db, ws)
    await db.commit()

    class Down(FakeLetterboxd):
        async def get_film(self, film_id):
            from letterboxd_mate.letterboxd import Unavailable

            raise Unavailable("down")

    down = Down()
    down.lists, down.order = lb.lists, lb.order
    down._film = lambda i: FilmSummary(id=i, name="x")  # type: ignore[assignment]
    # The film details come along with the list data, so force the film lookup to be needed:
    await db.execute(text("DELETE FROM letterboxd_films"))
    from letterboxd_mate.services import letterboxd_films

    async def no_store(db, films):
        return None

    original = letterboxd_films.store
    letterboxd_films.store = no_store
    try:
        with pytest.raises(Exception, match="down"):
            await tracking.run(db, down, action.id)
    finally:
        letterboxd_films.store = original
    await db.rollback()
    assert await messages_of(db, SimpleNamespace(id=ws_id)) == []
    assert (await db.scalars(select(ActionUserState))).all() == []


# --- the worker --------------------------------------------------------------------------


async def test_scheduler_runs_track_actions_hourly_and_handler_publishes(settings, app, db, lb):
    ws = await make_set(db)
    await add_list_action(db, ws)
    await add_dynamic_action(db, ws)
    await db.commit()

    worker = w.Worker(settings, periodic=[])
    worker.ctx.letterboxd = lb  # type: ignore[assignment]
    ws_id = ws.id
    await worker.schedule_once()
    tasks = list(await db.scalars(select(Task).order_by(Task.type)))
    assert [t.type for t in tasks] == ["action.track_dynamic_list.run", "action.track_list.run"]
    await worker.run_next()
    await worker.run_next()
    done = select(Task).execution_options(populate_existing=True)
    assert {t.status for t in await db.scalars(done)} == {"done"}
    assert len(await messages_of(db, SimpleNamespace(id=ws_id))) == 2
    await worker.schedule_once()
    assert len(list(await db.scalars(select(Task)))) == 2  # not due again within the hour


async def test_run_without_letterboxd_credentials_fails_visibly(settings, app, db):
    ws = await make_set(db)
    await add_list_action(db, ws)
    await db.commit()
    worker = w.Worker(settings, periodic=[])
    worker.ctx.letterboxd = None
    await worker.schedule_once()
    await worker.run_next()
    (t, *_) = await db.scalars(select(Task).execution_options(populate_existing=True))
    assert t.status == "pending" and "not configured" in t.error  # retried later


# --- channels ----------------------------------------------------------------------------


async def test_publish_enqueues_one_delivery_per_external_channel(
    settings, app, db, lb, monkeypatch
):
    delivered = []

    class Fake:
        queue = "fake"

        async def deliver(self, db, message, channel, ctx):
            delivered.append((message.type, channel.destination))

    async def external(db, set_id, letterboxd_id=None):
        return [channels.Channel("fake", "chat-1"), channels.Channel("fake", "chat-2")]

    monkeypatch.setitem(channels.HANDLERS, "fake", Fake())
    monkeypatch.setattr(channels, "external_channels", external)

    ws = await make_set(db)
    action = await add_list_action(db, ws)
    await db.commit()
    await tracking.run(db, lb, action.id)
    await db.commit()

    tasks = list(await db.scalars(select(Task).order_by(Task.throttle_key)))
    assert [(t.type, t.queue, t.throttle_key) for t in tasks] == [
        ("channel.deliver", "fake", "fake:chat-1"),
        ("channel.deliver", "fake", "fake:chat-2"),
    ]
    worker = w.Worker(settings, periodic=[], action_schedules=[])
    await worker.run_next()
    await worker.run_next()
    assert delivered == [("next_unwatched", "chat-1"), ("next_unwatched", "chat-2")]


def test_every_sort_has_a_films_page():
    from letterboxd_mate.services.actions import SORTS

    assert set(tracking.FILMS_PAGES) == set(SORTS)
