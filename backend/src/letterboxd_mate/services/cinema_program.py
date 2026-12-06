"""The `cinema_program` action (docs/spec/actions.md#cinema-program-execution).

A run is a **turn over the whole set**: all enabled cinema program actions of the set are looked
at together, so a film that shows up in several cinemas yields one message. Callers own the
transaction.
"""

import logging
import uuid
from dataclasses import dataclass, field
from datetime import UTC, date, datetime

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
    watchlists,
)
from .action_runs import record_run
from .actions import CINEMA_PROGRAM, ensure_cinemas

log = logging.getLogger(__name__)

WATCHLIST = "watchlist"  # services.actions.COMPARE_WITH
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


async def run(
    db: AsyncSession, kinoheld: KinoheldClient, letterboxd: LetterboxdClient, action_id: uuid.UUID
) -> int:
    """One run of a cinema program action. Returns the number of messages it produced."""
    action = await db.get(Action, action_id)
    if (
        action is None
        or not action.enabled
        or action.type != CINEMA_PROGRAM
        or WATCHLIST not in (action.compare_with or [])
    ):
        return 0
    # The turn: this action and the enabled siblings that compare with the watchlist.
    actions = [
        a
        for a in await db.scalars(
            select(Action)
            .where(Action.set_id == action.set_id, Action.type == CINEMA_PROGRAM, Action.enabled)
            .order_by(Action.created_at, Action.id)
        )
        if WATCHLIST in (a.compare_with or [])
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
        (s.letterboxd_id, s.film_id): s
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
        # The cinemas this user is compared against, in this turn.
        covered = {
            a.cinema_id: cinemas[a.cinema_id]
            for a in actions
            if user.id in users_of[a.id] and a.cinema_id in cinemas
        }
        try:
            async with db.begin_nested():  # a failing user must not undo the others
                try:  # the newest watchlist additions, if the activity is not fetched anyway
                    await activity_cache.sync(db, letterboxd, user.id)
                except LetterboxdError as e:
                    log.warning("Action %s: activity of %s not fetched: %s", action.id, user.id, e)
                watchlist = await watchlists.get(db, letterboxd, user.id)
                playing: dict[str, dict[str, TurnCinema]] = {}
                for cinema_id, tc in covered.items():
                    for film_id in tc.films.keys() & watchlist:
                        playing.setdefault(film_id, {})[cinema_id] = tc
                known_films = {f for (u, f) in states if u == user.id}
                pending: list[tuple[str, dict[str, TurnCinema], set[str]]] = []
                for film_id in sorted(playing.keys() | known_films):
                    now_in = playing.get(film_id, {})
                    state = states.get((user.id, film_id))
                    before = set(state.cinema_ids) if state else set()
                    # What the turn did not cover stays as it was.
                    after = set(now_in) | (before - covered.keys())
                    if set(now_in) - before:
                        pending.append((film_id, now_in, set(now_in) - before))
                    if after and state is None:
                        state = states[(user.id, film_id)] = CinemaFilmState(
                            set_id=action.set_id, letterboxd_id=user.id, film_id=film_id
                        )
                        db.add(state)
                    if state is not None:
                        if after:
                            state.cinema_ids = sorted(after)
                        else:
                            await db.delete(state)
                            del states[(user.id, film_id)]
                pending.sort(key=lambda p: min(tc.films[p[0]].shows[0] for tc in p[1].values()))
                for film_id, now_in, new in pending:
                    film = await letterboxd_films.get_film(db, letterboxd, film_id)
                    showings = sorted(
                        (
                            _showing(tc.cinema, tc.films[film_id], cinema_id in new)
                            for cinema_id, tc in now_in.items()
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
                        ),
                    )
                    produced += 1
        except NotFound as e:  # private or removed; anything else fails the run (retried)
            log.warning("Action %s: skipped user %s: %s", action.id, user.id, e)
            problems.append(f"{user.username}: {e}")
    await record_run(db, action, "; ".join(problems) or None)
    return produced
