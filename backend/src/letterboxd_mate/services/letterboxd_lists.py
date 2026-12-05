"""Letterboxd lists for the list selector, see docs/spec/actions.md, letterboxd-api.md and
caching.md. Callers own the transaction.
"""

import re
from datetime import UTC, datetime, timedelta
from urllib.parse import urlsplit

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..letterboxd import LetterboxdClient, LetterboxdError, ListSummary
from ..letterboxd import NotFound as LetterboxdNotFound
from ..models import LetterboxdList

LIST_TTL = timedelta(days=1)
MIN_QUERY_LENGTH = 2

_LID = re.compile(r"[A-Za-z0-9]{1,32}")


class LetterboxdListError(Exception):
    """Base class; the message is safe to show to users."""


class InvalidInput(LetterboxdListError):
    pass


class NotFound(LetterboxdListError):
    pass


def parse_list_url(raw: str) -> str:
    """The Letterboxd id of a `boxd.it/<id>` link."""
    raw = raw.strip()
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
    except ValueError:
        raise InvalidInput("That is not a valid URL.") from None
    segments = [s for s in parts.path.split("/") if s]
    if parts.scheme in ("http", "https") and host in (
        "letterboxd.com",
        "www.letterboxd.com",
    ):
        raise InvalidInput(
            "Links to letterboxd.com cannot be resolved. Use the share link (boxd.it/...) "
            "of the list, or search for it by name."
        )
    if parts.scheme not in ("http", "https") or host != "boxd.it" or len(segments) != 1:
        raise InvalidInput("Paste a list link like https://boxd.it/abc12, or search by name.")
    if not _LID.fullmatch(segments[0]):
        raise InvalidInput("That boxd.it link is not valid.")
    return segments[0]


def _now() -> datetime:
    return datetime.now(UTC)


async def _store(db: AsyncSession, summary: ListSummary) -> LetterboxdList:
    values = {
        "id": summary.id,
        "name": summary.name,
        "owner_username": summary.owner.username,
        "owner_display_name": summary.owner.display_name,
        "film_count": summary.film_count,
        "version": summary.version,
        "fetched_at": _now(),
    }
    stmt = insert(LetterboxdList).values(**values)
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[LetterboxdList.id],
            set_={k: v for k, v in values.items() if k != "id"},
        )
    )
    row = await db.scalar(
        select(LetterboxdList)
        .where(LetterboxdList.id == summary.id)
        .execution_options(populate_existing=True)
    )
    assert row is not None
    return row


async def get_list(
    db: AsyncSession,
    client: LetterboxdClient,
    list_id: str,
    *,
    fresh: bool = False,
    max_age: timedelta = LIST_TTL,
) -> LetterboxdList:
    """Cached snapshot; refetched if older than `max_age` or if `fresh` (caching.md).

    If a refetch fails and a cached copy exists, the stale copy is returned.
    """
    if not _LID.fullmatch(list_id):
        raise NotFound("No such Letterboxd list.")
    cached = await db.get(LetterboxdList, list_id)
    if cached is not None and not fresh and _now() - cached.fetched_at < max_age:
        return cached
    try:
        summary = await client.get_list(list_id)
    except LetterboxdNotFound:
        raise NotFound("No such Letterboxd list.") from None
    except LetterboxdError:
        if cached is not None:
            return cached
        raise
    return await _store(db, summary)


async def resolve_url(db: AsyncSession, client: LetterboxdClient, raw: str) -> LetterboxdList:
    return await get_list(db, client, parse_list_url(raw), fresh=True)


async def search(client: LetterboxdClient, query: str) -> list[ListSummary]:
    query = query.strip()
    if len(query) < MIN_QUERY_LENGTH:
        raise InvalidInput(f"Enter at least {MIN_QUERY_LENGTH} characters.")
    return await client.search_lists(query[:100])
