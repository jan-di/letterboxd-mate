"""The `activity` action (docs/spec/actions.md#activity). Callers own the transaction."""

import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..letterboxd import LetterboxdClient, LetterboxdError, NotFound
from ..messaging.types import (
    Activity,
    ActivityFilm,
    PronounRef,
    RankRef,
    ReviewRef,
    SourceRef,
    UserRef,
)
from ..models import Action, ActionUserState, LetterboxdUnwatched, LetterboxdUser
from . import activity_cache, film_stats, messages, rankings, tasks, tracking
from .action_runs import record_run
from .actions import ACTIVITY, TRACK_DYNAMIC_LIST, TRACK_LIST

log = logging.getLogger(__name__)

RANKED_KINDS = ("diary", "review")  # the activity that gets "rank in tracked lists"


class _RankSources:
    """The lists of the set's enabled track actions with *Show rank*, loaded on first use:
    (what to show, film id -> rank)."""

    def __init__(self, db: AsyncSession, client: LetterboxdClient, set_id: uuid.UUID):
        self._db, self._client, self._set_id = db, client, set_id
        self._loaded: list[tuple[SourceRef, dict[str, int]]] | None = None

    async def ranks_of(self, film_id: str) -> list[RankRef]:
        if self._loaded is None:
            self._loaded = await self._load()
        return [
            RankRef(source=ref, rank=ranks[film_id])
            for ref, ranks in self._loaded
            if film_id in ranks
        ]

    async def _load(self):
        actions = await self._db.scalars(
            select(Action).where(
                Action.set_id == self._set_id,
                Action.type.in_((TRACK_LIST, TRACK_DYNAMIC_LIST)),
                Action.enabled,
                Action.show_rank,
            )
        )
        sources = {tracking.source_of(a) for a in actions}  # two actions on one source count once
        loaded = []
        for source in sorted(sources, key=lambda s: s.ranking_key):
            try:
                ids = await rankings.ranking(self._db, self._client, source)
                ref = await tracking.source_ref(self._db, self._client, source)
            except LetterboxdError as e:  # the rank is a bonus: do not lose the activity
                log.warning("Rank in %s unavailable: %s", source.ranking_key, e)
                continue
            loaded.append((ref, {film_id: i + 1 for i, film_id in reversed(list(enumerate(ids)))}))
        return loaded


async def _message(
    db, client, user: LetterboxdUser, kind, when, data, ranks: _RankSources
) -> Activity:
    stats = await film_stats.get_stats(db, client, data.film.id)
    film = ActivityFilm(
        id=data.film.id,
        name=data.film.name,
        year=data.film.year,
        poster_url=data.film.poster_url,
        url=f"https://boxd.it/{data.film.id}",
        directors=data.film.directors,
        rating=stats.rating if stats else None,
        watches=stats.watches if stats else None,
        likes=stats.likes if stats else None,
        reviews=stats.reviews if stats else None,
        histogram=list(stats.histogram) if stats else None,
    )
    return Activity(
        kind=kind,
        when=when,
        user=UserRef(
            id=user.id,
            username=user.username,
            display_name=user.display_name,
            avatar_url=user.avatar_url,
        ),
        pronoun=PronounRef(**data.pronoun.model_dump()) if data.pronoun else None,
        film=film,
        rating=data.rating,
        liked=data.liked,
        rewatch=data.rewatch,
        tags=data.tags,
        review=ReviewRef(
            text=data.review_text, html=data.review_html, spoilers=data.review_spoilers
        )
        if data.review_text
        else None,
        ranks=await ranks.ranks_of(data.film.id) if kind in RANKED_KINDS else [],
    )


WATCH_KINDS = {"diary", "watch"}  # activity that means the user watched a film


async def _retrack_watched(db: AsyncSession, user: LetterboxdUser, film_ids: set[str]) -> None:
    """The user watched these films (diary entry or marked as watched): every enabled track
    action, of any set, whose announced next unwatched film for them is one of these is
    evaluated again right away, without waiting for the hourly run
    (docs/spec/actions.md#next-unwatched-tracking)."""
    stmt = (
        select(Action)
        .join(ActionUserState, ActionUserState.action_id == Action.id)
        .where(
            Action.type.in_((TRACK_LIST, TRACK_DYNAMIC_LIST)),
            Action.enabled,
            Action.track_next_unwatched,
            ActionUserState.letterboxd_id == user.id,
            ActionUserState.film_id.in_(film_ids),
        )
    )
    for action in await db.scalars(stmt):
        # The shared "next unwatched" answer is up to SHARED_WINDOW old: it is stale now.
        await db.execute(
            delete(LetterboxdUnwatched).where(
                LetterboxdUnwatched.source == tracking.source_of(action).unwatched_key,
                LetterboxdUnwatched.letterboxd_id == user.id,
            )
        )
        task_type = f"action.{action.type}.run"
        await tasks.enqueue(
            db,
            task_type,
            {"action_id": str(action.id)},
            dedupe_key=f"{task_type}:{action.id}:watched",
        )


TEST_WINDOW = timedelta(days=7)  # what a test run announces


async def run(
    db: AsyncSession, client: LetterboxdClient, action_id: uuid.UUID, *, force: bool = False
) -> int:
    """One run of an activity action. Returns the number of messages it produced. `force` (a
    test run): announce the activity of the last 7 days instead of what is newer than the state;
    the state moves as usual."""
    action = await db.get(Action, action_id)
    if action is None or not action.enabled or action.type != ACTIVITY:
        return 0
    kinds = set(action.activity_types or [])
    users = await tracking.active_users(db, action)
    states = {
        s.letterboxd_id: s
        for s in await db.scalars(
            select(ActionUserState).where(ActionUserState.action_id == action.id)
        )
    }
    ranks = _RankSources(db, client, action.set_id)
    produced = 0
    problems: list[str] = []
    for user in users:
        try:
            async with db.begin_nested():  # a failing user must not undo the others
                synced = await activity_cache.sync(db, client, user.id)
                state = states.get(user.id)
                if state is None:
                    # First time this action sees the user: the newest activity is the
                    # baseline, nothing from before is announced (a test run does announce).
                    states[user.id] = state = ActionUserState(
                        action_id=action.id,
                        letterboxd_id=user.id,
                        latest_activity_at=synced.newest_at,
                    )
                    db.add(state)
                    if not force:
                        continue
                watched = {
                    d.film.id
                    for _, _, d in await activity_cache.since(
                        db, user.id, state.latest_activity_at, WATCH_KINDS
                    )
                }
                if watched:
                    await _retrack_watched(db, user, watched)
                if kinds:
                    if force:
                        await activity_cache.backfill(db, client, user.id, TEST_WINDOW)
                    after = datetime.now(UTC) - TEST_WINDOW if force else state.latest_activity_at
                    for when, kind, data in await activity_cache.since(db, user.id, after, kinds):
                        message = await _message(db, client, user, kind, when, data, ranks)
                        await messages.publish(db, action.set_id, action.id, message, test=force)
                        produced += 1
                if synced.newest_at and (
                    state.latest_activity_at is None or synced.newest_at > state.latest_activity_at
                ):
                    state.latest_activity_at = synced.newest_at
        except NotFound as e:  # private or removed; anything else fails the run (retried)
            log.warning("Action %s: skipped user %s: %s", action.id, user.id, e)
            problems.append(f"{user.username}: {e}")
    await record_run(db, action, "; ".join(problems) or None)
    return produced
