"""Members' own activity, fetched once and shared by all actions (docs/spec/caching.md).

`sync` brings a member's cached activity up to date (at most once per ACTIVITY_WINDOW, and only
what is newer than the newest cached item); `since` reads it back for an action.
Callers own the transaction.
"""

from datetime import UTC, datetime, timedelta

from pydantic import BaseModel
from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..letterboxd import ActivityItem, LetterboxdClient
from ..models import LetterboxdActivity, LetterboxdActivitySync
from . import watchlists

ACTIVITY_WINDOW = timedelta(minutes=1)
ACTIVITY_RETENTION = timedelta(days=7)
FIRST_SYNC_ITEMS = 1  # a first look only needs the newest item (the baseline)
MAX_SYNC_ITEMS = 500

# Letterboxd activity type -> our id (services.actions.ACTIVITY_TYPES)
KINDS = {
    "DiaryEntryActivity": "diary",
    "ReviewActivity": "review",
    "WatchlistActivity": "watchlist",
    "FilmLikeActivity": "like",
    "FilmRatingActivity": "rating",
    # Not one of the announceable types (services.actions.ACTIVITY_TYPES): a film marked as
    # watched. Only used to notice watched films (services.activity._retrack_watched).
    "FilmWatchActivity": "watch",
}


class FilmData(BaseModel):
    id: str
    name: str
    year: int | None = None
    poster_url: str | None = None
    directors: list[str] = []


class PronounData(BaseModel):
    subject: str | None = None
    possessive: str | None = None


class ActivityData(BaseModel):
    """What is stored of an activity item: everything a message needs, independent of the API."""

    film: FilmData
    pronoun: PronounData | None = None
    rating: float | None = None
    liked: bool = False
    rewatch: bool = False
    tags: list[str] = []
    review_text: str | None = None
    review_html: str | None = None  # with formatting; absent in items cached before it existed
    review_spoilers: bool = False


def normalize(item: ActivityItem) -> tuple[str, ActivityData] | None:
    """(kind, data) of an item, or None for types and shapes we do not handle."""
    kind = KINDS.get(item.type)
    if kind is None:
        return None
    log = item.diary_entry if kind == "diary" else item.review if kind == "review" else None
    film = log.film if log else item.film
    if film is None:
        return None
    data = ActivityData(
        film=FilmData(
            id=film.id,
            name=film.name,
            year=film.release_year,
            poster_url=film.poster_url,
            directors=[d.name for d in film.directors],
        ),
        rating=log.rating if log else item.rating,
    )
    pronoun = item.member.pronoun if item.member else None
    if pronoun and (pronoun.subject or pronoun.possessive):
        data.pronoun = PronounData(subject=pronoun.subject, possessive=pronoun.possessive)
    if log:
        data.liked = log.like
        data.rewatch = bool(log.diary_details and log.diary_details.rewatch)
        data.tags = [t.display_tag for t in log.tags]
        if log.review:
            data.review_text = log.review.text
            data.review_html = log.review.html
            data.review_spoilers = log.review.contains_spoilers
    return kind, data


def _now() -> datetime:
    return datetime.now(UTC)


async def _store(db: AsyncSession, member_id: str, items: list[ActivityItem]) -> list[dict]:
    """Cache the items we handle; returns the stored rows."""
    rows = []
    for item in items:
        normalized = normalize(item)
        if normalized:
            kind, data = normalized
            rows.append(
                {
                    "member_id": member_id,
                    "when_created": item.when_created,
                    "type": kind,
                    "film_id": data.film.id,
                    "data": data.model_dump(mode="json"),
                }
            )
    if rows:
        await db.execute(insert(LetterboxdActivity).values(rows).on_conflict_do_nothing())
    return rows


async def backfill(
    db: AsyncSession, client: LetterboxdClient, member_id: str, window: timedelta
) -> None:
    """Make sure the last `window` of the member's activity is cached (a test run needs it; a
    first sync only takes the newest item). The sync state is left alone, and so is the cached
    watchlist: the old items say nothing about what is on it now."""
    items = await client.member_activity(member_id, since=_now() - window, limit=MAX_SYNC_ITEMS)
    await _store(db, member_id, items)


async def sync(
    db: AsyncSession, client: LetterboxdClient, member_id: str
) -> LetterboxdActivitySync:
    """Bring the member's cached activity up to date, unless that happened within the window.

    Raises the client's NotFound if the member's data cannot be read."""
    state = await db.get(LetterboxdActivitySync, member_id)
    if state is not None and _now() - state.fetched_at < ACTIVITY_WINDOW:
        return state
    items = await client.member_activity(
        member_id,
        since=state.newest_at if state else None,
        limit=MAX_SYNC_ITEMS if state else FIRST_SYNC_ITEMS,
    )
    rows = await _store(db, member_id, items)
    if rows:
        # We know these happened just now: keep the cached watchlist up to date (caching.md).
        await watchlists.add(
            db, member_id, [r["film_id"] for r in rows if r["type"] == "watchlist"]
        )
    newest = max(
        [i.when_created for i in items] + ([state.newest_at] if state and state.newest_at else []),
        default=None,
    )
    values = {"member_id": member_id, "newest_at": newest, "fetched_at": _now()}
    stmt = insert(LetterboxdActivitySync).values(**values)
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[LetterboxdActivitySync.member_id],
            set_={"newest_at": newest, "fetched_at": values["fetched_at"]},
        )
    )
    return await db.scalar(
        select(LetterboxdActivitySync)
        .where(LetterboxdActivitySync.member_id == member_id)
        .execution_options(populate_existing=True)
    )


async def since(
    db: AsyncSession, member_id: str, after: datetime | None, kinds: set[str]
) -> list[tuple[datetime, str, ActivityData]]:
    """Cached activity of the given kinds that is newer than `after`, oldest first."""
    stmt = (
        select(LetterboxdActivity)
        .where(LetterboxdActivity.member_id == member_id, LetterboxdActivity.type.in_(kinds))
        .order_by(
            LetterboxdActivity.when_created, LetterboxdActivity.type, LetterboxdActivity.film_id
        )
    )
    if after is not None:
        stmt = stmt.where(LetterboxdActivity.when_created > after)
    return [
        (a.when_created, a.type, ActivityData.model_validate(a.data))
        for a in await db.scalars(stmt)
    ]


async def purge(db: AsyncSession, older_than: timedelta) -> int:
    res = await db.execute(
        delete(LetterboxdActivity).where(LetterboxdActivity.when_created < _now() - older_than)
    )
    return res.rowcount
