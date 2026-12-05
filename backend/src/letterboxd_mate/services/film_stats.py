"""Film statistics, cached globally (docs/spec/caching.md). Callers own the transaction."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..letterboxd import LetterboxdClient, LetterboxdError
from ..models import LetterboxdFilmStats

log = logging.getLogger(__name__)
STATS_TTL = timedelta(days=1)


def _now() -> datetime:
    return datetime.now(UTC)


async def get_stats(
    db: AsyncSession, client: LetterboxdClient, film_id: str
) -> LetterboxdFilmStats | None:
    """Cached statistics, refetched when older than STATS_TTL. A stale copy is used if that
    fails; None if there is nothing at all (statistics are optional in messages)."""
    cached = await db.get(LetterboxdFilmStats, film_id)
    if cached is not None and _now() - cached.fetched_at < STATS_TTL:
        return cached
    try:
        stats = await client.film_statistics(film_id)
    except LetterboxdError as e:
        log.warning("Statistics of film %s unavailable: %s", film_id, e)
        return cached
    values = {
        "film_id": film_id,
        "rating": stats.rating,
        "watches": stats.counts.watches,
        "likes": stats.counts.likes,
        "reviews": stats.counts.reviews,
        "histogram": [b.count for b in stats.histogram],
        "fetched_at": _now(),
    }
    stmt = insert(LetterboxdFilmStats).values(**values)
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[LetterboxdFilmStats.film_id],
            set_={k: v for k, v in values.items() if k != "film_id"},
        )
    )
    return await db.scalar(
        select(LetterboxdFilmStats)
        .where(LetterboxdFilmStats.film_id == film_id)
        .execution_options(populate_existing=True)
    )
