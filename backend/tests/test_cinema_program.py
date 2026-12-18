"""The cinema program action (docs/spec/actions.md#cinema-program) with a fake Kinoheld and a fake
Letterboxd: matching, watchlists, the state of announcements and combining cinemas."""

from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from sqlalchemy import select, text
from test_activity import watchlist
from test_tracking import FakeLetterboxd, make_set, messages_of

from letterboxd_mate import worker as w
from letterboxd_mate.kinoheld import Program, ProgramFilm, Unavailable
from letterboxd_mate.letterboxd import ActivityItem, FilmSummary, NotFound, WatchedFilm
from letterboxd_mate.letterboxd import Unavailable as LetterboxdUnavailable
from letterboxd_mate.models import (
    Action,
    CinemaFilmState,
    KinoheldCinema,
    KinoheldFilmMatch,
    LetterboxdWatchlist,
    Task,
)
from letterboxd_mate.services import activity_cache, cinema_program, film_matching, watchlists

CET = timezone(timedelta(hours=1))


def show(days: float, hour: int = 20) -> datetime:
    """A showtime `days` from today at `hour`, in the cinema's time."""
    local = datetime.now(CET).replace(hour=hour, minute=0, second=0, microsecond=0)
    return local + timedelta(days=days)


def kfilm(
    id_: str, title="Heat", year=1995, directors=("Michael Mann",), days=(1,), **kw
) -> ProgramFilm:
    return ProgramFilm(
        id=id_,
        title=title,
        year=year,
        slug=f"{title.lower()}-{id_}",
        directors=list(directors),
        shows=[show(d) for d in days],
        **kw,
    )


class FakeKinoheld:
    def __init__(self):
        self.programs: dict[str, list[ProgramFilm]] = {}
        self.broken: set[str] = set()
        self.calls: list[str] = []

    async def get_program(self, cinema_id: str) -> Program:
        self.calls.append(cinema_id)
        if cinema_id in self.broken:
            raise Unavailable("Kinoheld is not reachable.")
        return Program(
            cinema_id=cinema_id,
            cinema_slug=f"cinema-{cinema_id}",
            city_slug="city",
            films=self.programs.get(cinema_id, []),
        )

    async def get_cinemas(self, ids):  # only asked if a cinema is too old
        raise AssertionError("cinemas are cached")


class FakeLB(FakeLetterboxd):
    def __init__(self):
        super().__init__()
        self.watchlists: dict[str, list[str]] = {}
        self.watched_films: dict[str, dict[str, float | None]] = {}  # member -> film -> rating
        self.watched = self._watched_films  # the base class keeps its own `watched` data
        self.titles: dict[str, list[FilmSummary]] = {}  # search text -> results
        self.activity: dict[str, list[dict]] = {}

    async def watchlist(self, member_id):
        self.calls.append(("watchlist", member_id))
        if member_id in self.private:
            raise NotFound("private")
        known = {f.id: f for found in self.titles.values() for f in found}
        return [known.get(i) or self._film(i) for i in self.watchlists.get(member_id, [])]

    async def _watched_films(self, member_id):
        self.calls.append(("watched", member_id))
        if member_id in self.private:
            raise NotFound("private")
        return [
            WatchedFilm(film=self._film(i), rating=r)
            for i, r in self.watched_films.get(member_id, {}).items()
        ]

    async def search_films(self, query, limit=10):
        self.calls.append(("search_films", query))
        return self.titles.get(query, [])

    async def member_activity(self, member_id, *, since=None, limit=100):
        self.calls.append(("member_activity", member_id))
        return [ActivityItem.model_validate(i) for i in self.activity.get(member_id, [])]


def lb_film(id_, name, year=1995, director="Michael Mann", **kw) -> FilmSummary:
    return FilmSummary(id=id_, name=name, releaseYear=year, directors=[{"name": director}], **kw)


@pytest.fixture
async def db(app):
    async with app.state.sessionmaker() as session:
        session.sync_session.expire_on_commit = False
        yield session


@pytest.fixture
def kh() -> FakeKinoheld:
    return FakeKinoheld()


@pytest.fixture
def lb() -> FakeLB:
    fake = FakeLB()
    fake.titles["Heat"] = [lb_film("heat", "Heat")]
    fake.titles["Ronin"] = [lb_film("ronin", "Ronin", 1998, "John Frankenheimer")]
    return fake


async def add_cinema_action(db, ws, cinema_id="C1", name="Babylon", **kw) -> Action:
    if await db.get(KinoheldCinema, cinema_id) is None:
        db.add(
            KinoheldCinema(
                id=cinema_id,
                name=name,
                street="Str. 1",
                postcode="10178",
                city="Berlin",
                fetched_at=datetime.now(UTC),
            )
        )
        await db.flush()
    action = Action(
        set_id=ws.id,
        type="cinema_program",
        cinema_id=cinema_id,
        compare_with=kw.pop("compare_with", ["watchlist"]),
        **kw,
    )
    db.add(action)
    await db.flush()
    return action


async def run(db, kh, lb, action) -> int:
    n = await cinema_program.run(db, kh, lb, action.id)
    await db.commit()
    return n


async def age_caches(db):
    """Let every cache of the action pass its age (the next hourly run, much later)."""
    for table in (
        "kinoheld_programs",
        "letterboxd_watchlist_sync",
        "letterboxd_watched_sync",
        "letterboxd_activity_sync",
    ):
        await db.execute(text(f"UPDATE {table} SET fetched_at = fetched_at - interval '1 day'"))
    await db.commit()


async def states_of(db, ws, source="watchlist"):
    rows = await db.scalars(
        select(CinemaFilmState)
        .where(CinemaFilmState.set_id == ws.id, CinemaFilmState.source == source)
        .execution_options(populate_existing=True)
    )
    return {(s.letterboxd_id, s.film_id): s.cinema_ids for s in rows}


# --- matching ----------------------------------------------------------------------------


def candidate(**kw) -> FilmSummary:
    return FilmSummary.model_validate(
        {
            "id": "x",
            "name": "Heat",
            "releaseYear": 1995,
            "directors": [{"name": "Michael Mann"}],
            **kw,
        }
    )


def test_german_title_is_found_through_alternative_names():
    wanted = kfilm("1", title="Der Pate", year=1972, directors=("Francis Ford Coppola",))
    film = lb_film(
        "pate",
        "The Godfather",
        1972,
        "Francis Ford Coppola",
        alternativeNames=["Der Pate", "Le Parrain"],
    )
    result = film_matching.best_match(wanted, [film])
    assert result and result[0].id == "pate" and result[1].total > 0.95


def test_year_is_compared_with_production_and_release_year():
    wanted = kfilm("1", title="Papaya", year=2025, release_year=2026, directors=())
    for year in (2025, 2026):
        assert film_matching.best_match(wanted, [lb_film("p", "Papaya", year)]) is not None


def test_a_remake_with_the_same_title_is_not_the_old_film():
    wanted = kfilm("1", title="Scarface", year=2026, directors=("Someone New",))
    assert (
        film_matching.best_match(wanted, [lb_film("old", "Scarface", 1983, "Brian De Palma")])
        is None
    )


def test_best_of_several_candidates_wins():
    wanted = kfilm("1", title="Heat", year=1995)
    wrong = [
        lb_film("tv", "Heat", 1986, "Jerry Jameson"),
        lb_film("heat2", "Heat", 2013, "Paul Feig"),
    ]
    right = lb_film("heat", "Heat", 1995)
    found = film_matching.best_match(wanted, [*wrong, right])
    assert found and found[0].id == "heat"


def test_same_director_and_year_matches_without_a_similar_title():
    wanted = kfilm(
        "1", title="Chihiros Reise ins Zauberland", year=2001, directors=("Hayao Miyazaki",)
    )
    film = lb_film("sa", "Spirited Away", 2001, "Hayao Miyazaki")
    assert film_matching.best_match(wanted, [film]) is not None
    # without the director, the title says nothing: no match
    assert (
        film_matching.best_match(
            kfilm("1", title="Chihiros Reise", year=2001, directors=()), [film]
        )
        is None
    )


def test_missing_data_is_skipped_not_punished():
    wanted = kfilm("1", title="Heat", year=None, directors=())
    wanted.year = None
    s = film_matching.score(wanted, candidate())
    assert s.total == 1.0 and s.year_diff is None


async def test_match_is_searched_once_and_unmatched_films_again_after_a_week(db, lb):
    films = [kfilm("1"), kfilm("2", title="Unknown", directors=())]
    assert await film_matching.match_films(db, lb, films) == {"1": "heat", "2": None}
    await db.commit()
    first = len([c for c in lb.calls if c[0] == "search_films"])
    assert await film_matching.match_films(db, lb, films) == {"1": "heat", "2": None}
    assert len([c for c in lb.calls if c[0] == "search_films"]) == first  # all cached

    await db.execute(
        text("UPDATE kinoheld_film_matches SET fetched_at = fetched_at - interval '8 days'")
    )
    await db.commit()
    lb.titles["Unknown"] = [lb_film("unk", "Unknown", 1995)]  # Letterboxd got it meanwhile
    assert await film_matching.match_films(db, lb, films) == {"1": "heat", "2": "unk"}
    assert len([c for c in lb.calls if c == ("search_films", "Heat")]) == 1  # matches are for good
    row = await db.get(KinoheldFilmMatch, "1")
    assert row.film_id == "heat" and row.score and row.score > 0.9


async def test_the_original_title_is_searched_first_and_the_title_only_if_needed(db, lb):
    lb.titles["The Hunger Games"] = [lb_film("hg", "The Hunger Games", 2026, "Francis Lawrence")]
    film = kfilm(
        "9",
        title="Die Tribute von Panem",
        title_original="The Hunger Games",
        year=2026,
        directors=("Francis Lawrence",),
    )
    assert await film_matching.match_films(db, lb, [film]) == {"9": "hg"}
    assert [c[1] for c in lb.calls if c[0] == "search_films"] == ["The Hunger Games"]


async def test_a_subtitle_of_the_cinema_is_dropped_if_the_search_finds_nothing(db, lb):
    lb.titles["BTS World Tour Arirang Jakarta"] = [
        lb_film("bts", "BTS WORLD TOUR 'ARIRANG' In Jakarta", 2026, "Ha Jung-jae")
    ]
    film = kfilm(
        "9",
        title="BTS World Tour Arirang Jakarta: Live Viewing",
        title_original="BTS WORLD TOUR 'ARIRANG' IN JAKARTA: LIVE VIEWING",
        year=None,
        directors=("Ha Jung-jae",),
    )
    assert await film_matching.match_films(db, lb, [film]) == {"9": "bts"}
    searched = [c[1] for c in lb.calls if c[0] == "search_films"]
    assert searched[-1] == "BTS World Tour Arirang Jakarta" and len(searched) == 4


async def test_the_subtitle_is_kept_when_the_full_title_already_matches(db, lb):
    lb.titles["Heat: Director's Cut"] = [lb_film("heat", "Heat: Director's Cut")]
    lb.titles["Heat"] = [lb_film("other", "Heat", 1986, "Dick Richards")]
    film = kfilm("9", title="Heat: Director's Cut")
    assert await film_matching.match_films(db, lb, [film]) == {"9": "heat"}
    assert [c[1] for c in lb.calls if c[0] == "search_films"] == ["Heat: Director's Cut"]


# --- the action --------------------------------------------------------------------------


async def test_announces_a_watchlist_film_with_cinema_and_days(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws)
    kh.programs["C1"] = [
        kfilm("1", days=(2, 3, 9)),
        kfilm("2", title="Ronin", year=1998, directors=("John Frankenheimer",)),
    ]
    lb.watchlists["U1"] = ["heat"]  # Ronin is shown but not wanted
    await db.commit()

    assert await run(db, kh, lb, action) == 1
    (m,) = await messages_of(db, ws)
    assert (m.type, m.version, m.action_id) == ("cinema_match", 1, action.id)
    assert m.payload["user"]["id"] == "U1"
    assert m.payload["film"]["name"] == "Heat" and m.payload["film"]["watches"] == 1200
    (c,) = m.payload["cinemas"]
    assert (c["name"], c["city"], c["new"]) == ("Babylon", "Berlin", True)
    assert c["url"] == "https://www.kinoheld.de/kino/city/cinema-C1/vorstellungen?showGroups=heat-1"
    assert c["next_show"].startswith(show(2).strftime("%Y-%m-%d")) and c["next_show"].endswith(
        "+01:00"
    )
    assert c["show_count"] == 3
    assert c["dates"] == [show(d).strftime("%Y-%m-%d") for d in (2, 3, 9)]
    assert await states_of(db, ws) == {("U1", "heat"): ["C1"]}


async def test_nothing_is_repeated_and_programs_and_matches_are_cached(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws)
    kh.programs["C1"] = [kfilm("1")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()

    assert await run(db, kh, lb, action) == 1
    for _ in range(2):
        assert await run(db, kh, lb, action) == 0
    assert kh.calls == ["C1"]
    assert lb.count("search_films") == 1
    assert lb.count("watchlist") == 1


async def test_forced_run_announces_current_matches_again_as_test(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws)
    kh.programs["C1"] = [kfilm("1")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    assert await run(db, kh, lb, action) == 1
    assert await run(db, kh, lb, action) == 0

    n = await cinema_program.run(db, kh, lb, action.id, force=True)
    await db.commit()
    assert n == 1
    first, again = await messages_of(db, ws)
    assert (first.test, again.test) == (False, True)
    assert [c["new"] for c in again.payload["cinemas"]] == [True]
    assert await run(db, kh, lb, action) == 0  # and the state is unharmed


async def test_forced_run_only_looks_at_its_own_cinema(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws)
    other = await add_cinema_action(db, ws, cinema_id="C2")
    kh.programs["C1"] = [kfilm("1")]
    kh.programs["C2"] = [kfilm("1")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    kh.calls.clear()

    await cinema_program.run(db, kh, lb, action.id, force=True)
    assert kh.calls == ["C1"]
    kh.calls.clear()
    await cinema_program.run(db, kh, lb, other.id)
    assert kh.calls == ["C2"]  # C1 is cached from the test run; this turn covers both cinemas


async def test_gone_is_silent_and_coming_back_is_announced_again(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws)
    kh.programs["C1"] = [kfilm("1")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    assert await run(db, kh, lb, action) == 1

    kh.programs["C1"] = []
    await age_caches(db)
    assert await run(db, kh, lb, action) == 0  # not shown anywhere anymore: saved, not announced
    assert await states_of(db, ws) == {}

    kh.programs["C1"] = [kfilm("1", days=(5,))]
    await age_caches(db)
    assert await run(db, kh, lb, action) == 1
    assert len(await messages_of(db, ws)) == 2


async def test_a_short_gap_in_the_program_is_not_a_departure(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws)
    kh.programs["C1"] = [kfilm("1")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    grace = timedelta(hours=24)

    async def go() -> int:
        n = await cinema_program.run(db, kh, lb, action.id, grace=grace)
        await db.commit()
        return n

    assert await go() == 1
    kh.programs["C1"] = []  # Kinoheld drops the film for a moment...
    await age_caches(db)
    assert await go() == 0
    assert await states_of(db, ws) == {("U1", "heat"): ["C1"]}  # kept within the grace
    kh.programs["C1"] = [kfilm("1")]  # ...and it is back
    await age_caches(db)
    assert await go() == 0
    assert len(await messages_of(db, ws)) == 1
    state = (await db.scalars(select(CinemaFilmState))).one()
    assert state.gone_since == {}


async def test_a_gap_longer_than_the_grace_period_is_a_departure(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws)
    kh.programs["C1"] = [kfilm("1")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    grace = timedelta(hours=24)

    async def go() -> int:
        n = await cinema_program.run(db, kh, lb, action.id, grace=grace)
        await db.commit()
        return n

    assert await go() == 1
    kh.programs["C1"] = []
    await age_caches(db)
    assert await go() == 0
    state = (await db.scalars(select(CinemaFilmState))).one()
    state.gone_since = {"C1": (datetime.now(UTC) - timedelta(hours=25)).isoformat()}
    await db.commit()
    await age_caches(db)
    assert await go() == 0
    assert await states_of(db, ws) == {}  # the grace has passed
    kh.programs["C1"] = [kfilm("1")]
    await age_caches(db)
    assert await go() == 1


async def test_a_new_cinema_is_announced_with_all_cinemas_and_marks_the_new_one(db, kh, lb):
    ws = await make_set(db)
    a = await add_cinema_action(db, ws, "C1", "Babylon")
    kh.programs["C1"] = [kfilm("1", days=(3,))]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    await run(db, kh, lb, a)

    b = await add_cinema_action(db, ws, "C2", "Cinemaxx")
    kh.programs["C2"] = [kfilm("77", days=(1,))]  # the same film, other Kinoheld id
    await db.commit()
    assert await run(db, kh, lb, b) == 1
    m = (await messages_of(db, ws))[-1]
    assert [(c["name"], c["new"]) for c in m.payload["cinemas"]] == [
        ("Cinemaxx", True),  # earliest showtime first
        ("Babylon", False),
    ]
    assert await run(db, kh, lb, a) == 0  # the run of the other action finds nothing new
    assert await states_of(db, ws) == {("U1", "heat"): ["C1", "C2"]}


async def test_several_cinemas_at_once_are_one_message(db, kh, lb):
    ws = await make_set(db)
    a = await add_cinema_action(db, ws, "C1", "Babylon")
    b = await add_cinema_action(db, ws, "C2", "Cinemaxx")
    kh.programs["C1"] = [kfilm("1")]
    kh.programs["C2"] = [kfilm("77")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()

    assert await run(db, kh, lb, a) == 1
    assert await run(db, kh, lb, b) == 0
    (m,) = await messages_of(db, ws)
    assert len(m.payload["cinemas"]) == 2 and all(c["new"] for c in m.payload["cinemas"])


async def test_moving_to_another_cinema_is_announced_with_only_that_cinema(db, kh, lb):
    ws = await make_set(db)
    a = await add_cinema_action(db, ws, "C1", "Babylon")
    await add_cinema_action(db, ws, "C2", "Cinemaxx")
    kh.programs["C1"] = [kfilm("1")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    await run(db, kh, lb, a)

    kh.programs["C1"] = []
    kh.programs["C2"] = [kfilm("77")]
    await age_caches(db)
    assert await run(db, kh, lb, a) == 1
    m = (await messages_of(db, ws))[-1]
    assert [c["name"] for c in m.payload["cinemas"]] == ["Cinemaxx"]
    assert await states_of(db, ws) == {("U1", "heat"): ["C2"]}


async def test_a_cinema_that_cannot_be_read_is_left_out_and_its_state_kept(db, kh, lb):
    ws = await make_set(db)
    a = await add_cinema_action(db, ws, "C1", "Babylon")
    await add_cinema_action(db, ws, "C2", "Cinemaxx")
    kh.programs["C1"] = [kfilm("1")]
    kh.programs["C2"] = [kfilm("77")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    await run(db, kh, lb, a)

    kh.broken.add("C2")
    kh.programs["C1"] = []
    await age_caches(db)
    await db.execute(
        text("DELETE FROM kinoheld_programs WHERE cinema_id = 'C2'")
    )  # nothing to fall back on
    await db.commit()
    assert await run(db, kh, lb, a) == 0
    assert await states_of(db, ws) == {("U1", "heat"): ["C2"]}  # C2 is unknown, not gone

    kh.broken.clear()  # C2 is back and still shows it: not a new cinema
    await age_caches(db)
    assert await run(db, kh, lb, a) == 0


async def test_own_cinema_failing_fails_the_run_visibly(db, kh, lb):
    ws = await make_set(db)
    a = await add_cinema_action(db, ws)
    lb.watchlists["U1"] = ["heat"]
    kh.broken.add("C1")
    await db.commit()
    with pytest.raises(Unavailable):
        await cinema_program.run(db, kh, lb, a.id)


async def test_users_are_compared_separately_and_restricted_actions_respected(db, kh, lb):
    ws = await make_set(db, users=("U1", "U2"))
    a = await add_cinema_action(db, ws, "C1", "Babylon")
    b = await add_cinema_action(db, ws, "C2", "Cinemaxx", users_restricted=True)  # nobody
    kh.programs["C1"] = [kfilm("1")]
    kh.programs["C2"] = [kfilm("77", days=(0.5,))]
    lb.watchlists["U1"] = ["heat"]
    lb.watchlists["U2"] = ["heat", "x"]
    await db.commit()

    assert await run(db, kh, lb, a) == 2
    msgs = await messages_of(db, ws)
    assert {m.payload["user"]["id"] for m in msgs} == {"U1", "U2"}
    assert all([c["name"] for c in m.payload["cinemas"]] == ["Babylon"] for m in msgs)
    assert b.users_restricted


async def test_disabled_or_not_comparing_actions_do_nothing(db, kh, lb):
    ws = await make_set(db)
    off = await add_cinema_action(db, ws, "C1", enabled=False)
    none = await add_cinema_action(db, ws, "C2", compare_with=[])
    kh.programs["C1"] = kh.programs["C2"] = [kfilm("1")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    assert await run(db, kh, lb, off) == 0
    assert await run(db, kh, lb, none) == 0
    assert kh.calls == []


async def test_showtimes_in_the_past_do_not_count(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws)
    kh.programs["C1"] = [kfilm("1", days=(-2, -1))]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    assert await run(db, kh, lb, action) == 0
    kh.programs["C1"] = [kfilm("1", days=(-1, 2))]
    await age_caches(db)
    assert await run(db, kh, lb, action) == 1
    assert (await messages_of(db, ws))[0].payload["cinemas"][0]["dates"] == [
        show(2).strftime("%Y-%m-%d")
    ]


async def test_private_user_is_skipped_and_reported(db, kh, lb):
    ws = await make_set(db, users=("U1", "U2"))
    action = await add_cinema_action(db, ws)
    kh.programs["C1"] = [kfilm("1")]
    lb.watchlists["U1"] = lb.watchlists["U2"] = ["heat"]
    lb.private.add("U1")
    await db.commit()
    assert await run(db, kh, lb, action) == 1
    (m,) = [m for m in await messages_of(db, ws) if m.type == "cinema_match"]
    assert m.payload["user"]["id"] == "U2"
    refreshed = await db.scalar(
        select(Action).where(Action.id == action.id).execution_options(populate_existing=True)
    )
    assert refreshed.last_ok is False and "u1" in refreshed.last_error


# --- watchlist cache ---------------------------------------------------------------------


async def test_watchlist_is_cached_and_kept_up_to_date_by_activity(db, lb):
    lb.watchlists["U1"] = ["a", "b"]
    assert await watchlists.get(db, lb, "U1") == {"a", "b"}
    assert await watchlists.get(db, lb, "U1") == {"a", "b"}
    assert lb.count("watchlist") == 1

    lb.activity["U1"] = [watchlist(5, "c")]
    await activity_cache.sync(db, lb, "U1")  # the activity says "c" was just added
    assert await watchlists.get(db, lb, "U1") == {"a", "b", "c"}
    assert lb.count("watchlist") == 1  # without reading the watchlist again

    await db.execute(
        text("UPDATE letterboxd_watchlist_sync SET fetched_at = fetched_at - interval '7h'")
    )
    lb.watchlists["U1"] = ["a", "c", "d"]  # "b" was removed, which only a full read can see
    assert await watchlists.get(db, lb, "U1") == {"a", "c", "d"}


async def test_activity_does_not_invent_a_watchlist(db, lb):
    lb.activity["U1"] = [watchlist(5, "c")]
    await activity_cache.sync(db, lb, "U1")
    assert list(await db.scalars(select(LetterboxdWatchlist))) == []
    lb.watchlists["U1"] = ["a"]
    assert await watchlists.get(db, lb, "U1") == {"a"}


async def test_stale_watchlist_is_used_if_the_refresh_fails_but_not_found_is_raised(db, lb):
    lb.watchlists["U1"] = ["a"]
    await watchlists.get(db, lb, "U1")
    await db.execute(
        text("UPDATE letterboxd_watchlist_sync SET fetched_at = fetched_at - interval '7h'")
    )

    async def broken(member_id):
        raise LetterboxdUnavailable("down")

    lb.watchlist = broken
    assert await watchlists.get(db, lb, "U1") == {"a"}

    async def private(member_id):
        raise NotFound("private")

    lb.watchlist = private
    with pytest.raises(NotFound):
        await watchlists.get(db, lb, "U1")


# --- scheduling --------------------------------------------------------------------------


async def test_scheduler_runs_cinema_actions_hourly_and_the_handler_publishes(
    settings, app, db, kh, lb
):
    ws = await make_set(db)
    await add_cinema_action(db, ws)
    kh.programs["C1"] = [kfilm("1")]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()

    worker = w.Worker(settings, periodic=[])
    worker.ctx.letterboxd = lb  # type: ignore[assignment]
    worker.ctx.kinoheld = kh  # type: ignore[assignment]
    ws_id = ws.id
    await worker.schedule_once()
    assert [t.type for t in await db.scalars(select(Task))] == ["action.cinema_program.run"]
    await worker.run_next()
    done = select(Task).execution_options(populate_existing=True)
    assert {t.status for t in await db.scalars(done)} == {"done"}
    assert len(await messages_of(db, SimpleNamespace(id=ws_id))) == 1
    await worker.schedule_once()
    assert len(list(await db.scalars(select(Task)))) == 1  # not due again within the hour


async def test_a_kinoheld_failure_is_shown_on_the_action(settings, app, db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws)
    kh.broken.add("C1")
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    action_id = action.id

    worker = w.Worker(settings, periodic=[])
    worker.ctx.letterboxd = lb  # type: ignore[assignment]
    worker.ctx.kinoheld = kh  # type: ignore[assignment]
    await worker.schedule_once()
    await worker.run_next()
    refreshed = await db.scalar(
        select(Action).where(Action.id == action_id).execution_options(populate_existing=True)
    )
    assert refreshed.last_ok is False and refreshed.last_error == "Kinoheld is not reachable."


async def test_a_third_cinema_is_announced_together_with_the_two_known_ones(db, kh, lb):
    ws = await make_set(db)
    a = await add_cinema_action(db, ws, "C1", "Babylon")
    b = await add_cinema_action(db, ws, "C2", "Cinemaxx")
    kh.programs["C1"] = [kfilm("1", days=(3,))]
    kh.programs["C2"] = [kfilm("2", days=(2,))]
    lb.watchlists["U1"] = ["heat"]
    await db.commit()
    assert await run(db, kh, lb, a) == 1

    c = await add_cinema_action(db, ws, "C3", "Kinopolis")
    kh.programs["C3"] = [kfilm("3", days=(1,))]
    await db.commit()
    for action in (c, a, b):  # whichever action runs first
        await run(db, kh, lb, action)
    msgs = await messages_of(db, ws)
    assert len(msgs) == 2
    assert [(x["name"], x["new"]) for x in msgs[-1].payload["cinemas"]] == [
        ("Kinopolis", True),
        ("Cinemaxx", False),
        ("Babylon", False),
    ]


# --- watched films -----------------------------------------------------------------------


async def test_a_watched_film_is_announced_with_the_rating_when_it_starts_playing(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws, compare_with=["watched"])
    kh.programs["C1"] = [kfilm("1")]
    lb.watched_films["U1"] = {"heat": 4.5}
    await db.commit()

    assert await run(db, kh, lb, action) == 1
    (m,) = await messages_of(db, ws)
    assert (m.payload["source"], m.payload["rating"]) == ("watched", 4.5)
    assert [c["name"] for c in m.payload["cinemas"]] == ["Babylon"]
    assert await states_of(db, ws, "watched") == {("U1", "heat"): ["C1"]}
    assert await states_of(db, ws) == {}
    assert ("watchlist", "U1") not in lb.calls
    assert await run(db, kh, lb, action) == 0


async def test_the_minimum_rating_decides_which_watched_films_count(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws, compare_with=["watched"], min_rating=4.0)
    kh.programs["C1"] = [
        kfilm("1"),
        kfilm("2", title="Ronin", year=1998, directors=("John Frankenheimer",)),
    ]
    lb.watched_films["U1"] = {"heat": 3.5, "ronin": None}  # too low, not rated
    await db.commit()
    assert await run(db, kh, lb, action) == 0

    action.min_rating = None  # without a minimum every watched film counts
    await age_caches(db)
    assert await run(db, kh, lb, action) == 0  # ...but both were playing already: silent
    assert await states_of(db, ws, "watched") == {("U1", "heat"): ["C1"], ("U1", "ronin"): ["C1"]}


async def test_a_film_that_is_playing_when_it_is_watched_is_silent_until_it_comes_back(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws, compare_with=["watched"])
    kh.programs["C1"] = [kfilm("1")]
    await db.commit()
    assert await run(db, kh, lb, action) == 0  # playing, not watched yet: only remembered

    lb.watched_films["U1"] = {"heat": 5.0}  # watched in the cinema
    await age_caches(db)
    assert await run(db, kh, lb, action) == 0
    kh.programs["C1"] = []  # it left the cinemas...
    await age_caches(db)
    assert await run(db, kh, lb, action) == 0
    assert await states_of(db, ws, "watched") == {}

    kh.programs["C1"] = [kfilm("1", days=(30,))]  # ...and comes back, e.g. for a jubilee
    await age_caches(db)
    assert await run(db, kh, lb, action) == 1
    (m,) = await messages_of(db, ws)
    assert m.payload["source"] == "watched"


async def test_a_further_cinema_of_a_playing_watched_film_is_not_announced(db, kh, lb):
    ws = await make_set(db)
    a1 = await add_cinema_action(db, ws, "C1", "Babylon", compare_with=["watched"])
    await add_cinema_action(db, ws, "C2", "Kino 2", compare_with=["watched"])
    kh.programs["C1"] = [kfilm("1")]
    lb.watched_films["U1"] = {"heat": 5.0}
    await db.commit()
    assert await run(db, kh, lb, a1) == 1  # it starts to play

    kh.programs["C2"] = [kfilm("9")]
    await age_caches(db)
    assert await run(db, kh, lb, a1) == 0
    assert await states_of(db, ws, "watched") == {("U1", "heat"): ["C1", "C2"]}


async def test_a_film_on_the_watchlist_and_watched_is_one_message(db, kh, lb):
    ws = await make_set(db)
    action = await add_cinema_action(db, ws, compare_with=["watchlist", "watched"])
    kh.programs["C1"] = [kfilm("1")]
    lb.watchlists["U1"] = ["heat"]
    lb.watched_films["U1"] = {"heat": 4.0}
    await db.commit()

    assert await run(db, kh, lb, action) == 1
    (m,) = await messages_of(db, ws)
    assert m.payload["source"] == "watchlist" and "rating" not in m.payload
    assert await states_of(db, ws) == {("U1", "heat"): ["C1"]}
    assert await states_of(db, ws, "watched") == {("U1", "heat"): ["C1"]}


async def test_the_options_of_an_action_only_apply_to_its_own_cinema(db, kh, lb):
    ws = await make_set(db)
    a1 = await add_cinema_action(db, ws, "C1", "Babylon", compare_with=["watchlist"])
    await add_cinema_action(db, ws, "C2", "Kino 2", compare_with=["watched"], min_rating=4.5)
    kh.programs["C1"] = [kfilm("1")]
    kh.programs["C2"] = [kfilm("1")]
    lb.watched_films["U1"] = {"heat": 4.0}  # below the minimum of C2; C1 does not look at it
    await db.commit()
    assert await run(db, kh, lb, a1) == 0
