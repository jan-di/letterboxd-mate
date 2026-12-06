"""Next unwatched tracking for `track_list` and `track_dynamic_list` actions
(docs/spec/actions.md#next-unwatched-tracking). Callers own the transaction."""

import logging
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from ..letterboxd import LetterboxdClient, NotFound
from ..messaging.types import ActivityFilm, NextUnwatched, SourceRef, UserRef
from ..models import (
    Action,
    ActionLetterboxdUser,
    ActionUserState,
    LetterboxdFilm,
    LetterboxdUser,
    SetLetterboxdUser,
)
from . import film_stats, letterboxd_films, messages, rankings
from .action_runs import record_run
from .actions import DEFAULT_LIMIT, DEFAULT_SORT, TRACK_DYNAMIC_LIST, TRACK_LIST

log = logging.getLogger(__name__)

# The Letterboxd page that shows each order (the Films page, "popular", ...).
FILMS_PAGES = {
    "film_name": "/by/name",
    "release_latest": "/by/release",
    "release_earliest": "/by/release-earliest",
    "rating_high": "/by/rating",
    "rating_low": "/by/rating-lowest",
    "duration_longest": "/by/longest",
    "duration_shortest": "/by/shortest",
    "popularity": "/popular",
    "popularity_week": "/popular/this/week",
    "popularity_month": "/popular/this/month",
    "popularity_year": "/popular/this/year",
}


def source_of(action: Action) -> rankings.Source:
    if action.type == TRACK_LIST:
        assert action.list_id
        return rankings.Source("list", list_id=action.list_id)
    return rankings.Source(
        "dynamic_list",
        sort=action.sort or DEFAULT_SORT,
        limit=action.list_limit or DEFAULT_LIMIT,
    )


async def active_users(db: AsyncSession, action: Action) -> list[LetterboxdUser]:
    """The Letterboxd users the action works with: all of its set, or its restriction."""
    if action.users_restricted:
        link = ActionLetterboxdUser
        where = link.action_id == action.id
    else:
        link = SetLetterboxdUser
        where = link.set_id == action.set_id
    stmt = (
        select(LetterboxdUser)
        .join(link, link.letterboxd_id == LetterboxdUser.id)
        .where(where)
        .order_by(LetterboxdUser.username, LetterboxdUser.id)
    )
    return list(await db.scalars(stmt))


async def film_block(
    db: AsyncSession, client: LetterboxdClient, film: LetterboxdFilm
) -> ActivityFilm:
    """The film as messages show it: details, directors and (if available) statistics."""
    stats = await film_stats.get_stats(db, client, film.id)
    return ActivityFilm(
        id=film.id,
        name=film.name,
        year=film.release_year,
        poster_url=film.poster_url,
        url=f"https://boxd.it/{film.id}",
        directors=film.directors or [],
        rating=stats.rating if stats else None,
        watches=stats.watches if stats else None,
        likes=stats.likes if stats else None,
        reviews=stats.reviews if stats else None,
        histogram=list(stats.histogram) if stats else None,
    )


async def source_ref(
    db: AsyncSession, client: LetterboxdClient, source: rankings.Source
) -> SourceRef:
    if source.kind == "list":
        header = await rankings.list_header(db, client, source.list_id)
        return SourceRef(kind="list", name=header.name, url=f"https://boxd.it/{source.list_id}")
    return SourceRef(
        kind="dynamic_list",
        sort=source.sort,
        limit=source.limit,
        url="https://letterboxd.com/films" + FILMS_PAGES[source.sort],
    )


async def run(
    db: AsyncSession, client: LetterboxdClient, action_id: uuid.UUID, *, force: bool = False
) -> int:
    """One run of a track action. Returns the number of messages it produced. `force` (a test
    run): announce the current next unwatched film of every user even if it did not change."""
    action = await db.get(Action, action_id)
    if (
        action is None
        or not action.enabled
        or action.type not in (TRACK_LIST, TRACK_DYNAMIC_LIST)
        or not action.track_next_unwatched
    ):
        return 0
    source = source_of(action)
    users = await active_users(db, action)
    if not users:
        return 0

    produced = 0
    problems: list[str] = []
    refetched = False  # a missing film refetches the ranking at most once per run
    ref: SourceRef | None = None
    ranks: list[str] | None = None
    states = {
        s.letterboxd_id: s
        for s in await db.scalars(
            select(ActionUserState).where(ActionUserState.action_id == action.id)
        )
    }
    for user in users:
        try:
            async with db.begin_nested():  # a failing user must not undo the others
                film_id = await rankings.next_unwatched(db, client, source, user.id)
                if film_id is not None:
                    if ranks is None:
                        ranks = await rankings.ranking(db, client, source)
                    if film_id not in ranks and not refetched:
                        # Not in the ranking we have: it may be stale (the list changed, or
                        # the order moved). Look again once per run, unless someone fetched it
                        # moments ago, in which case the film really is not in it.
                        refetched = True
                        age = await rankings.ranking_age(db, source)
                        if age is None or age >= rankings.SHARED_WINDOW:
                            ranks = await rankings.ranking(db, client, source, force=True)
                rank = (
                    ranks.index(film_id) + 1 if film_id is not None and film_id in ranks else None
                )
                if film_id is not None and rank is None:
                    if source.kind == "list":
                        log.warning("Action %s: film %s not in its list", action.id, film_id)
                        continue  # inconsistent for now (the list just changed); next run
                    film_id = None  # beyond the limit of a dynamic list: nothing left to watch
                state = states.get(user.id)
                if (
                    not force
                    and state is not None
                    and (state.film_id, state.rank) == (film_id, rank)
                ):
                    continue
                if ref is None:
                    ref = await source_ref(db, client, source)
                film = await letterboxd_films.get_film(db, client, film_id) if film_id else None
                await messages.publish(
                    db,
                    action.set_id,
                    action.id,
                    NextUnwatched(
                        user=UserRef(
                            id=user.id,
                            username=user.username,
                            display_name=user.display_name,
                            avatar_url=user.avatar_url,
                        ),
                        source=ref,
                        film=await film_block(db, client, film) if film else None,
                        rank=rank,
                    ),
                    test=force,
                )
                if state is None:
                    state = states[user.id] = ActionUserState(
                        action_id=action.id, letterboxd_id=user.id
                    )
                    db.add(state)
                state.film_id, state.rank = film_id, rank
                produced += 1
        except NotFound as e:  # private or removed; anything else fails the run (retried)
            log.warning("Action %s: skipped user %s: %s", action.id, user.id, e)
            problems.append(f"{user.username}: {e}")
    await record_run(db, action, "; ".join(problems) or None)
    return produced
