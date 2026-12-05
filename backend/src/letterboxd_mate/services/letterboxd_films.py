"""Film details, cached globally (docs/spec/caching.md). Callers own the transaction."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..letterboxd import FilmSummary, LetterboxdClient, LetterboxdError
from ..models import LetterboxdFilm

FILM_TTL = timedelta(days=30)


def _now() -> datetime:
    return datetime.now(UTC)


async def store(db: AsyncSession, films: list[FilmSummary]) -> None:
    """Save film details that came along with other data (lists, rankings)."""
    now = _now()
    unique = {
        f.id: {
            "id": f.id,
            "name": f.name,
            "release_year": f.release_year,
            "poster_url": f.poster_url,
            "directors": [d.name for d in f.directors],
            "fetched_at": now,
        }
        for f in films
    }
    rows = list(unique.values())
    for i in range(0, len(rows), 1000):
        stmt = insert(LetterboxdFilm).values(rows[i : i + 1000])
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=[LetterboxdFilm.id],
                set_={
                    c: stmt.excluded[c]
                    for c in ("name", "release_year", "poster_url", "directors", "fetched_at")
                },
            )
        )


async def get_film(db: AsyncSession, client: LetterboxdClient, film_id: str) -> LetterboxdFilm:
    """Cached details, refetched when older than FILM_TTL (or stored without directors); a stale
    copy is used if that fails."""
    cached = await db.get(LetterboxdFilm, film_id)
    if (
        cached is not None
        and cached.directors is not None
        and _now() - cached.fetched_at < FILM_TTL
    ):
        return cached
    try:
        film = await client.get_film(film_id)
    except LetterboxdError:
        if cached is not None:
            return cached
        raise
    await store(db, [film])
    row = await db.scalar(
        select(LetterboxdFilm)
        .where(LetterboxdFilm.id == film_id)
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row
