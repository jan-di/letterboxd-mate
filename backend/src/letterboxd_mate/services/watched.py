"""Members' watched films with their ratings, cached globally (docs/spec/caching.md). Callers own
the transaction.

The list is read in full when it is older than WATCHED_TTL; it is not kept up to date in between.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..letterboxd import LetterboxdClient, LetterboxdError, NotFound
from ..models import LetterboxdWatched, LetterboxdWatchedSync
from . import letterboxd_films

log = logging.getLogger(__name__)

WATCHED_TTL = timedelta(hours=6)


def _now() -> datetime:
    return datetime.now(UTC)


async def get(
    db: AsyncSession, client: LetterboxdClient, member_id: str
) -> dict[str, float | None]:
    """The films the member has watched (film id -> rating, None if not rated). Raises the
    client's NotFound if it cannot be read; other errors fall back to the cached copy if there
    is one."""
    sync = await db.get(LetterboxdWatchedSync, member_id)
    if sync is None or _now() - sync.fetched_at >= WATCHED_TTL:
        try:
            films = await client.watched(member_id)
        except NotFound:
            raise
        except LetterboxdError:
            if sync is None:
                raise
            log.warning(
                "Watched films of %s could not be refreshed, using the cached ones", member_id
            )
        else:
            await letterboxd_films.store(db, [w.film for w in films])
            await db.execute(
                delete(LetterboxdWatched).where(LetterboxdWatched.member_id == member_id)
            )
            rows = list(
                {
                    w.film.id: {"member_id": member_id, "film_id": w.film.id, "rating": w.rating}
                    for w in films
                }.values()
            )
            for i in range(0, len(rows), 5000):
                await db.execute(insert(LetterboxdWatched).values(rows[i : i + 5000]))
            stmt = insert(LetterboxdWatchedSync).values(member_id=member_id, fetched_at=_now())
            await db.execute(
                stmt.on_conflict_do_update(
                    index_elements=[LetterboxdWatchedSync.member_id],
                    set_={"fetched_at": stmt.excluded.fetched_at},
                )
            )
    result = await db.execute(
        select(LetterboxdWatched.film_id, LetterboxdWatched.rating).where(
            LetterboxdWatched.member_id == member_id
        )
    )
    return {film_id: rating for film_id, rating in result}
