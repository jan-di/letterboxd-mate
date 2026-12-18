"""The `cinema_program` action (docs/spec/actions.md#cinema-program-execution).

A run is a **turn over the whole set**: all enabled cinema program actions of the set are looked
at together, so a film that shows up in several cinemas yields one message. Callers own the
transaction.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..kinoheld import KinoheldClient, KinoheldError, Program
from ..letterboxd import LetterboxdClient, LetterboxdError, NotFound
from ..messaging.types import CinemaMatch, CinemaShowing, UserRef
from ..models import Action, CinemaFilmState, KinoheldCinema, LetterboxdUser
from . import (
    activity_cache,
    film_matching,
    kinoheld_programs,
    letterboxd_films,
    messages,
    tracking,
    watched,
    watchlists,
)
from .action_runs import record_run
from .actions import CINEMA_PROGRAM, ensure_cinemas

log = logging.getLogger(__name__)

WATCHLIST = "watchlist"  # services.actions.COMPARE_WITH
WATCHED = "watched"
MAX_DATES = 14


@dataclass
class Showing:
    """One film in one cinema's program, matched to a Letterboxd film."""

    url: str
    shows: list[datetime] = field(default_factory=list)  # upcoming, ascending


@dataclass
class TurnCinema:
    cinema: KinoheldCinema
    films: dict[str, Showing]  # Letterboxd film id -> showing


@dataclass
class Covered:
    """A cinema of the turn as one user is compared with it: which sources the actions of that
    cinema (that cover the user) ask for, and the lowest minimum rating of those that ask for
    `watched` (None: some action takes any rating)."""

    tc: TurnCinema
    watchlist: bool = False
    watched: bool = False
    min_rating: float | None = None
    _seen_watched: bool = False

    def add(self, action: Action) -> None:
        with_ = action.compare_with or []
        self.watchlist |= WATCHLIST in with_
        if WATCHED in with_:
            self.min_rating = (
                action.min_rating
                if not self._seen_watched
                else (
                    None
                    if None in (self.min_rating, action.min_rating)
                    else min(self.min_rating, action.min_rating)  # type: ignore[type-var]
                )
            )
            self._seen_watched = self.watched = True

    def qualifies(self, rating: float | None) -> bool:
        return self.min_rating is None or (rating is not None and rating >= self.min_rating)


async def _load_cinema(
    db: AsyncSession,
    kinoheld: KinoheldClient,
    letterboxd: LetterboxdClient,
    cinema_id: str,
    now: datetime,
) -> tuple[Program, dict[str, Showing]]:
    """The cinema's program and its upcoming showings by Letterboxd film id."""
    await ensure_cinemas(db, kinoheld, [cinema_id])
    program = await kinoheld_programs.get(db, kinoheld, cinema_id)
    upcoming = [f for f in program.films if any(s >= now for s in f.shows)]
    matches = await film_matching.match_films(db, letterboxd, upcoming)
    films: dict[str, Showing] = {}
    for f in upcoming:
        film_id = matches.get(f.id)
        if film_id is None:
            continue
        showing = films.setdefault(film_id, Showing(url=program.film_url(f)))
        showing.shows = sorted(set(showing.shows) | {s for s in f.shows if s >= now})
    return program, films


def _showing(cinema: KinoheldCinema, showing: Showing, new: bool) -> CinemaShowing:
    dates: list[date] = []
    for s in showing.shows:
        if s.date() not in dates:
            dates.append(s.date())  # the offset is the cinema's own: this is its local day
    return CinemaShowing(
        name=cinema.name,
        city=cinema.city,
        url=showing.url,
        next_show=showing.shows[0],
        dates=dates[:MAX_DATES],
        show_count=len(showing.shows),
        new=new,
    )


@dataclass
class Announcement:
    film_id: str
    source: str  # `watchlist` or `watched`
    now_in: dict[str, TurnCinema]  # cinema id -> cinema, the cinemas that show the film
    new: set[str]  # of these, the ones to mark as new
    rating: float | None = None  # watched: the user's rating


async def _advance(
    db: AsyncSession,
    states: dict[tuple[str, str, str], CinemaFilmState],
    set_id: uuid.UUID,
    user_id: str,
    source: str,
    covered: set[str],
    playing: dict[str, dict[str, TurnCinema]],
    now: datetime,
    grace: timedelta,
) -> dict[str, set[str]]:
    """Move the state of one source of one user to what the turn saw (`playing`: film id -> the
    covered cinemas that show it) and return, per film, what the state was before. What the turn
    did not cover stays as it was; a film shown nowhere loses its state. A covered cinema that
    stopped showing the film stays in the state for `grace` (so a short gap in the program is
    not a departure); it counts as before for the announcement."""
    known = {f for (u, f, src) in states if u == user_id and src == source}
    before_of: dict[str, set[str]] = {}
    for film_id in playing.keys() | known:
        now_in = playing.get(film_id, {})
        state = states.get((user_id, film_id, source))
        before = set(state.cinema_ids) if state else set()
        before_of[film_id] = before
        gone = dict(state.gone_since or {}) if state else {}
        kept: set[str] = set()
        for c in (before & covered) - set(now_in):  # missing now: still within the grace?
            since = datetime.fromisoformat(gone.get(c) or now.isoformat())
            if now - since < grace:
                kept.add(c)
                gone[c] = since.isoformat()
        gone = {c: t for c, t in gone.items() if c in kept or c not in covered}
        after = set(now_in) | (before - covered) | kept
        if after and state is None:
            state = states[(user_id, film_id, source)] = CinemaFilmState(
                set_id=set_id, letterboxd_id=user_id, film_id=film_id, source=source
            )
            db.add(state)
        if state is not None:
            if after:
                state.cinema_ids = sorted(after)
                state.gone_since = gone
            else:
                await db.delete(state)
                del states[(user_id, film_id, source)]
    return before_of


async def _evaluate(
    db: AsyncSession,
    letterboxd: LetterboxdClient,
    action: Action,
    user: LetterboxdUser,
    covered: dict[str, Covered],
    states: dict[tuple[str, str, str], CinemaFilmState],
    now: datetime,
    grace: timedelta,
    force: bool = False,
) -> list[Announcement]:
    """What to announce for the user in this turn; updates the state. `force` (a test run):
    everything that matches now is announced, whatever the state was."""
    set_id = action.set_id
    announcements: dict[str, Announcement] = {}

    on_watchlist = {c for c, cov in covered.items() if cov.watchlist}
    if on_watchlist:
        try:  # the newest watchlist additions, if the activity is not fetched anyway
            await activity_cache.sync(db, letterboxd, user.id)
        except LetterboxdError as e:
            log.warning("Action %s: activity of %s not fetched: %s", action.id, user.id, e)
        wanted = await watchlists.get(db, letterboxd, user.id)
        playing: dict[str, dict[str, TurnCinema]] = {}
        for cinema_id in on_watchlist:
            tc = covered[cinema_id].tc
            for film_id in tc.films.keys() & wanted:
                playing.setdefault(film_id, {})[cinema_id] = tc
        before_of = await _advance(
            db, states, set_id, user.id, WATCHLIST, on_watchlist, playing, now, grace
        )
        for film_id, now_in in playing.items():
            new = set(now_in) if force else set(now_in) - before_of[film_id]
            if new:
                announcements[film_id] = Announcement(film_id, WATCHLIST, now_in, new)

    on_watched = {c for c, cov in covered.items() if cov.watched}
    if on_watched:
        seen = await watched.get(db, letterboxd, user.id)
        # The state holds every film that plays, not only those that qualify: a film that is
        # already playing when the user watches it must stay silent until it comes back.
        playing = {}
        for cinema_id in on_watched:
            tc = covered[cinema_id].tc
            for film_id in tc.films:
                playing.setdefault(film_id, {})[cinema_id] = tc
        before_of = await _advance(
            db, states, set_id, user.id, WATCHED, on_watched, playing, now, grace
        )
        for film_id, now_in in playing.items():
            if film_id not in seen or (before_of[film_id] and not force):
                continue
            rating = seen[film_id]
            matching = {c: tc for c, tc in now_in.items() if covered[c].qualifies(rating)}
            if not matching:
                continue
            if film_id in announcements:  # also on the watchlist: one message
                announcements[film_id].now_in |= matching
                continue
            announcements[film_id] = Announcement(film_id, WATCHED, matching, set(matching), rating)
    return list(announcements.values())


async def run(
    db: AsyncSession,
    kinoheld: KinoheldClient,
    letterboxd: LetterboxdClient,
    action_id: uuid.UUID,
    *,
    force: bool = False,
    grace: timedelta = timedelta(0),
) -> int:
    """One run of a cinema program action. Returns the number of messages it produced. `force`
    (a test run): announce every current match, whatever the state was, and only look at this
    action's own cinema instead of the whole Set. `grace`: how
    long a film may be missing from a cinema before it counts as gone."""
    action = await db.get(Action, action_id)
    if (
        action is None
        or not action.enabled
        or action.type != CINEMA_PROGRAM
        or not action.compare_with
    ):
        return 0
    # The turn: this action and the enabled siblings that compare with anything. A test run
    # looks at this action alone.
    if force:
        actions = [action]
    else:
        actions = [
            a
            for a in await db.scalars(
                select(Action)
                .where(
                    Action.set_id == action.set_id, Action.type == CINEMA_PROGRAM, Action.enabled
                )
                .order_by(Action.created_at, Action.id)
            )
            if a.compare_with
        ]
    users_of = {a.id: {u.id: u for u in await tracking.active_users(db, a)} for a in actions}
    users: dict[str, LetterboxdUser] = {}
    for found in users_of.values():
        users.update(found)
    if not users:
        return 0

    now = datetime.now(UTC)
    cinemas: dict[str, TurnCinema] = {}
    # Our own cinema first: if it cannot be read the run fails (and is retried). A sibling's
    # problem is left to that sibling's own run.
    for a in sorted(actions, key=lambda a: a.id != action.id):
        assert a.cinema_id
        if a.cinema_id in cinemas:
            continue
        try:
            _, films = await _load_cinema(db, kinoheld, letterboxd, a.cinema_id, now)
        except KinoheldError as e:
            if a.id == action.id:
                raise
            log.warning("Action %s: cinema %s left out of the turn: %s", action.id, a.cinema_id, e)
            continue
        cinemas[a.cinema_id] = TurnCinema(await db.get(KinoheldCinema, a.cinema_id), films)

    states = {
        (s.letterboxd_id, s.film_id, s.source): s
        for s in await db.scalars(
            select(CinemaFilmState).where(
                CinemaFilmState.set_id == action.set_id,
                CinemaFilmState.letterboxd_id.in_(users),
            )
        )
    }
    produced = 0
    problems: list[str] = []
    for user in sorted(users.values(), key=lambda u: (u.username, u.id)):
        # The cinemas this user is compared against, in this turn, with what for.
        covered: dict[str, Covered] = {}
        for a in actions:
            if user.id in users_of[a.id] and a.cinema_id in cinemas:
                covered.setdefault(a.cinema_id, Covered(cinemas[a.cinema_id])).add(a)
        try:
            async with db.begin_nested():  # a failing user must not undo the others
                pending = await _evaluate(
                    db, letterboxd, action, user, covered, states, now, grace, force
                )
                pending.sort(
                    key=lambda p: min(tc.films[p.film_id].shows[0] for tc in p.now_in.values())
                )
                for p in pending:
                    film = await letterboxd_films.get_film(db, letterboxd, p.film_id)
                    showings = sorted(
                        (
                            _showing(tc.cinema, tc.films[p.film_id], cinema_id in p.new)
                            for cinema_id, tc in p.now_in.items()
                        ),
                        key=lambda s: (s.next_show, s.name),
                    )
                    await messages.publish(
                        db,
                        action.set_id,
                        action.id,
                        CinemaMatch(
                            when=now,
                            user=UserRef(
                                id=user.id,
                                username=user.username,
                                display_name=user.display_name,
                                avatar_url=user.avatar_url,
                            ),
                            film=await tracking.film_block(db, letterboxd, film),
                            cinemas=showings,
                            source=p.source,  # type: ignore[arg-type]
                            rating=p.rating,
                        ),
                        test=force,
                    )
                    produced += 1
        except NotFound as e:  # private or removed; anything else fails the run (retried)
            log.warning("Action %s: skipped user %s: %s", action.id, user.id, e)
            problems.append(f"{user.username}: {e}")
    await record_run(db, action, "; ".join(problems) or None)
    return produced
