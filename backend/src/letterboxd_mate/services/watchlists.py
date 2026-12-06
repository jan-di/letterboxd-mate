"""Members' watchlists, cached globally (docs/spec/caching.md). Callers own the transaction.

A watchlist is read in full when it is older than WATCHLIST_TTL; in between `add` keeps it up to
date with the films that activity says were added.
"""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy import String, delete, exists, func, literal, select
from sqlalchemy.dialects.postgresql import ARRAY, insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..letterboxd import LetterboxdClient, LetterboxdError, NotFound
from ..models import LetterboxdWatchlist, LetterboxdWatchlistSync
from . import letterboxd_films

log = logging.getLogger(__name__)

WATCHLIST_TTL = timedelta(hours=6)


def _now() -> datetime:
    return datetime.now(UTC)


async def get(db: AsyncSession, client: LetterboxdClient, member_id: str) -> set[str]:
    """The ids of the films on the member's watchlist. Raises the client's NotFound if it cannot be
    read; other errors fall back to the cached copy if there is one."""
    sync = await db.get(LetterboxdWatchlistSync, member_id)
    if sync is None or _now() - sync.fetched_at >= WATCHLIST_TTL:
        try:
            films = await client.watchlist(member_id)
        except NotFound:
            raise
        except LetterboxdError:
            if sync is None:
                raise
            log.warning("Watchlist of %s could not be refreshed, using the cached one", member_id)
        else:
            await letterboxd_films.store(db, films)
            await db.execute(
                delete(LetterboxdWatchlist).where(LetterboxdWatchlist.member_id == member_id)
            )
            ids = list(dict.fromkeys(f.id for f in films))
            for i in range(0, len(ids), 5000):
                await db.execute(
                    insert(LetterboxdWatchlist).values(
                        [{"member_id": member_id, "film_id": f} for f in ids[i : i + 5000]]
                    )
                )
            stmt = insert(LetterboxdWatchlistSync).values(member_id=member_id, fetched_at=_now())
            await db.execute(
                stmt.on_conflict_do_update(
                    index_elements=[LetterboxdWatchlistSync.member_id],
                    set_={"fetched_at": stmt.excluded.fetched_at},
                )
            )
    return set(
        await db.scalars(
            select(LetterboxdWatchlist.film_id).where(LetterboxdWatchlist.member_id == member_id)
        )
    )


async def add(db: AsyncSession, member_id: str, film_ids: list[str]) -> None:
    """Add films the member just put on their watchlist to the cached one. Does nothing for a
    member whose watchlist was never read in full (that read will include them)."""
    if not film_ids:
        return
    stmt = (
        insert(LetterboxdWatchlist)
        .from_select(
            ["member_id", "film_id"],
            select(literal(member_id), func.unnest(literal(film_ids, ARRAY(String)))).where(
                exists().where(LetterboxdWatchlistSync.member_id == member_id)
            ),
        )
        .on_conflict_do_nothing()
    )
    await db.execute(stmt)
