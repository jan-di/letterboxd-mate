"""Rankings and next unwatched films with shared fetching (docs/spec/caching.md).

Everything here is keyed by the remote source, never by workspace or action: whoever needs the
data first fetches it, the others reuse it. Callers own the transaction.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..letterboxd import LetterboxdClient
from ..models import LetterboxdList, LetterboxdRanking, LetterboxdUnwatched
from . import letterboxd_films, letterboxd_lists
from .actions import SORTS

# Data that must not be old is reused within this window (shared fetching); it is much shorter
# than the hourly runs, so a run never sees data older than its predecessor.
SHARED_WINDOW = timedelta(minutes=10)
LIST_RANKING_MAX_AGE = timedelta(days=7)  # safety net while the list version is unchanged
UNVERSIONED_RANKING_TTL = timedelta(hours=1)  # lists without a version, dynamic lists
FILMS_RANKING_TTL = timedelta(hours=1)


def _now() -> datetime:
    return datetime.now(UTC)


@dataclass(frozen=True)
class Source:
    """An ordered sequence of films: a list, or the top `limit` films of an order."""

    kind: str  # `list` or `dynamic_list`
    list_id: str | None = None
    sort: str | None = None  # our id, see services.actions.SORTS
    limit: int | None = None

    @property
    def ranking_key(self) -> str:
        return f"list:{self.list_id}" if self.kind == "list" else f"films:{self.sort}:{self.limit}"

    @property
    def unwatched_key(self) -> str:
        return f"list:{self.list_id}" if self.kind == "list" else f"films:{self.sort}"


async def _save_ranking(
    db: AsyncSession, key: str, film_ids: list[str], version: str | None
) -> None:
    values = {"key": key, "film_ids": film_ids, "version": version, "fetched_at": _now()}
    stmt = insert(LetterboxdRanking).values(**values)
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[LetterboxdRanking.key],
            set_={k: v for k, v in values.items() if k != "key"},
        )
    )


async def list_header(
    db: AsyncSession, client: LetterboxdClient, list_id: str, *, fresh: bool = False
) -> LetterboxdList:
    """The list's snapshot including its version, at most SHARED_WINDOW old (or fetched now)."""
    return await letterboxd_lists.get_list(db, client, list_id, fresh=fresh, max_age=SHARED_WINDOW)


async def ranking(
    db: AsyncSession, client: LetterboxdClient, source: Source, *, force: bool = False
) -> list[str]:
    """Film ids of the source, in order.

    A list's ranking is reused while the list's version is unchanged; a dynamic list's for
    FILMS_RANKING_TTL. `force` refetches regardless (a film that must be in it was missing).
    """
    key = source.ranking_key
    cached = await db.get(LetterboxdRanking, key)
    age = _now() - cached.fetched_at if cached else None
    version: str | None = None
    if source.kind == "list":
        assert source.list_id
        header = await list_header(db, client, source.list_id, fresh=force)
        version = header.version
        if version is not None:
            valid = cached is not None and cached.version == version and age < LIST_RANKING_MAX_AGE
        else:
            valid = cached is not None and age < UNVERSIONED_RANKING_TTL
    else:
        valid = cached is not None and age < FILMS_RANKING_TTL
    if valid and not force:
        return list(cached.film_ids)
    if source.kind == "list":
        films = await client.list_films(source.list_id)
    else:
        films = await client.films(SORTS[source.sort], limit=source.limit)
    await letterboxd_films.store(db, films)  # the details came along; no need to ask again
    ids = [f.id for f in films]
    await _save_ranking(db, key, ids, version)
    return ids


async def ranking_age(db: AsyncSession, source: Source) -> timedelta | None:
    cached = await db.get(LetterboxdRanking, source.ranking_key)
    return _now() - cached.fetched_at if cached else None


async def next_unwatched(
    db: AsyncSession, client: LetterboxdClient, source: Source, letterboxd_id: str
) -> str | None:
    """Id of the first film of the source the user has not watched; None if they saw all.

    Never older than SHARED_WINDOW. Raises the client's NotFound if the user's data is
    unreadable.
    """
    row = await db.get(LetterboxdUnwatched, (source.unwatched_key, letterboxd_id))
    if row is not None and _now() - row.fetched_at < SHARED_WINDOW:
        return row.film_id
    if source.kind == "list":
        films = await client.list_films(source.list_id, unwatched_by=letterboxd_id, limit=1)
    else:
        films = await client.films(SORTS[source.sort], unwatched_by=letterboxd_id, limit=1)
    film_id = films[0].id if films else None
    await letterboxd_films.store(db, films)
    values = {
        "source": source.unwatched_key,
        "letterboxd_id": letterboxd_id,
        "film_id": film_id,
        "fetched_at": _now(),
    }
    stmt = insert(LetterboxdUnwatched).values(**values)
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[LetterboxdUnwatched.source, LetterboxdUnwatched.letterboxd_id],
            set_={"film_id": film_id, "fetched_at": values["fetched_at"]},
        )
    )
    return film_id
