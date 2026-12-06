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
MAX_SITE_CANDIDATES = 5

_LID = re.compile(r"[A-Za-z0-9]{1,32}")


class LetterboxdListError(Exception):
    """Base class; the message is safe to show to users."""


class InvalidInput(LetterboxdListError):
    pass


class NotFound(LetterboxdListError):
    pass


_SITE_HOSTS = {"letterboxd.com", "www.letterboxd.com"}
_SLUG = re.compile(r"[A-Za-z0-9_-]{1,200}")
_USERNAME = re.compile(r"[A-Za-z0-9_]{1,40}")


def parse_list_url(raw: str) -> tuple[str, str] | tuple[str, str, str]:
    """('lid', <id>) for a `boxd.it/<id>` link, ('site', <username>, <slug>) for a
    `letterboxd.com/<username>/list/<slug>/` link."""
    raw = raw.strip()
    if "://" not in raw:
        raw = "https://" + raw
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
    except ValueError:
        raise InvalidInput("That is not a valid URL.") from None
    segments = [s for s in parts.path.split("/") if s]
    hint = "Paste a list link like https://boxd.it/abc12 or letterboxd.com/<user>/list/<name>/."
    if parts.scheme not in ("http", "https"):
        raise InvalidInput(hint)
    if host == "boxd.it" and len(segments) == 1:
        if not _LID.fullmatch(segments[0]):
            raise InvalidInput("That boxd.it link is not valid.")
        return "lid", segments[0]
    if host in _SITE_HOSTS and len(segments) >= 3 and segments[1] == "list":
        user, slug = segments[0], segments[2]
        if not _USERNAME.fullmatch(user) or not _SLUG.fullmatch(slug):
            raise InvalidInput("That letterboxd.com link is not valid.")
        return "site", user.lower(), slug.lower()
    raise InvalidInput(hint)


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


async def _find_by_site_link(client: LetterboxdClient, username: str, slug: str) -> ListSummary:
    """The website refuses automated requests, so the list is found through the API search (by
    the words of the slug). Search results carry no links, so the candidates owned by the user
    are fetched and the one whose letterboxd.com link matches exactly is taken."""
    query = slug.replace("-", " ")[:100]
    candidates = [
        found
        for found in await client.search_lists(query, limit=20)
        if found.owner.username.lower() == username
    ]
    for candidate in candidates[:MAX_SITE_CANDIDATES]:
        full = await client.get_list(candidate.id)
        url = full.site_url
        segments = [s for s in urlsplit(url).path.split("/") if s] if url else []
        if len(segments) >= 3 and (segments[0].lower(), segments[2].lower()) == (username, slug):
            return full
    raise NotFound("That list was not found. Please provide a boxd.it link of the list instead.")


async def resolve_url(db: AsyncSession, client: LetterboxdClient, raw: str) -> LetterboxdList:
    parsed = parse_list_url(raw)
    if parsed[0] == "lid":
        return await get_list(db, client, parsed[1], fresh=True)
    try:
        summary = await _find_by_site_link(client, parsed[1], parsed[2])
    except LetterboxdNotFound:
        raise NotFound("No such Letterboxd list.") from None
    return await _store(db, summary)


async def search(client: LetterboxdClient, query: str) -> list[ListSummary]:
    query = query.strip()
    if len(query) < MIN_QUERY_LENGTH:
        raise InvalidInput(f"Enter at least {MIN_QUERY_LENGTH} characters.")
    return await client.search_lists(query[:100])
