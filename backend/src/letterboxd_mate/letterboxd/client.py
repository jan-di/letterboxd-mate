"""Async client for the Letterboxd API, see docs/spec/letterboxd-api.md.

Knows nothing about sets, the database or caching (docs/spec/integrations.md).
"""

import asyncio
import re
import time
from collections.abc import Callable
from datetime import datetime

import httpx
from pydantic import BaseModel, ValidationError

from .errors import (
    AuthFailed,
    InvalidRequest,
    NotFound,
    RateLimited,
    Unavailable,
)
from .models import (
    ActivityItem,
    FilmStatistics,
    FilmSummary,
    ListSummary,
    MemberSummary,
    Page,
    SearchItem,
    SearchResponse,
    WatchedFilm,
)

DEFAULT_BASE_URL = "https://api.letterboxd.com/api/v0"
TOKEN_MARGIN = 60  # renew this many seconds before the token expires
PER_PAGE = 100
ACTIVITY_TYPES = (
    "DiaryEntryActivity",
    "ReviewActivity",
    "WatchlistActivity",
    "FilmLikeActivity",
    "FilmRatingActivity",
    "FilmWatchActivity",  # not announced; only triggers a new look at tracked lists
)
MAX_PAGES = 50  # guards against a cursor that never ends
_USERNAME = re.compile(r"[A-Za-z0-9_]{2,15}")


class LetterboxdClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        *,
        http: httpx.AsyncClient | None = None,
        base_url: str = DEFAULT_BASE_URL,
    ) -> None:
        self._client_id = client_id
        self._client_secret = client_secret
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(10.0))
        self._owns_http = http is None
        self._base = base_url.rstrip("/")
        self._token: str | None = None
        self._token_expires = 0.0
        self._token_lock = asyncio.Lock()

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    # --- auth --------------------------------------------------------------------------

    async def _access_token(self, *, renew: bool = False) -> str:
        async with self._token_lock:
            if renew or self._token is None or time.monotonic() >= self._token_expires:
                self._token = None
                resp = await self._send(
                    "POST",
                    f"{self._base}/auth/token",
                    data={
                        "grant_type": "client_credentials",
                        "client_id": self._client_id,
                        "client_secret": self._client_secret,
                    },
                    headers={"Accept": "application/json"},
                )
                if resp.status_code in (400, 401, 403):
                    raise AuthFailed("Letterboxd rejected the API credentials.")
                self._raise_for_status(resp)
                try:
                    body = resp.json()
                    self._token = str(body["access_token"])
                    expires_in = float(body.get("expires_in", 3600))
                except ValueError, KeyError, TypeError:
                    raise Unavailable("Unexpected response from Letterboxd.") from None
                self._token_expires = time.monotonic() + max(expires_in - TOKEN_MARGIN, 0)
            return self._token

    # --- transport ---------------------------------------------------------------------

    async def _send(self, method: str, url: str, **kwargs) -> httpx.Response:
        try:
            return await self._http.request(method, url, **kwargs)
        except httpx.HTTPError:
            # Deliberately no details: the request may carry credentials.
            raise Unavailable("Letterboxd is not reachable.") from None

    @staticmethod
    def _raise_for_status(resp: httpx.Response) -> None:
        code = resp.status_code
        if code < 400:
            return
        if code == 404:
            raise NotFound("Not found on Letterboxd.")
        if code == 400:
            raise InvalidRequest("Letterboxd rejected the request.")
        if code == 429:
            try:
                retry_after = float(resp.headers.get("retry-after", ""))
            except ValueError:
                retry_after = None
            raise RateLimited(retry_after=retry_after)
        if code in (401, 403):
            raise AuthFailed("Letterboxd refused access.")
        raise Unavailable(f"Letterboxd error ({code}).")

    async def _get(self, path: str, params: dict | None = None) -> httpx.Response:
        for attempt in (0, 1):
            token = await self._access_token(renew=attempt == 1)
            resp = await self._send(
                "GET",
                f"{self._base}{path}",
                params=params,
                headers={"Authorization": f"Bearer {token}", "Accept": "application/json"},
            )
            if resp.status_code != 401 or attempt == 1:
                break  # a 401 on the first try means the token went stale: renew once
        self._raise_for_status(resp)
        return resp

    @staticmethod
    def _parse[M: BaseModel](model: type[M], data) -> M:
        try:
            return model.model_validate(data)
        except ValidationError:
            raise Unavailable("Unexpected response from Letterboxd.") from None

    # --- members -----------------------------------------------------------------------

    async def get_member(self, member_id: str) -> MemberSummary:
        """Raises NotFound for unknown ids and for members that opted out of the API."""
        resp = await self._get(f"/member/{member_id}")
        return self._parse(MemberSummary, resp.json())

    async def search_members(self, query: str, limit: int = 10) -> list[MemberSummary]:
        resp = await self._get(
            "/search",
            {
                "input": query,
                "include": "MemberSearchItem",
                "searchMethod": "Autocomplete",
                "perPage": limit,
            },
        )
        items: list[SearchItem] = self._parse(SearchResponse, resp.json()).items
        return [i.member for i in items if i.type == "MemberSearchItem" and i.member]

    async def member_id_for_username(self, username: str) -> str:
        """Usernames are unique (case-insensitively). The website refuses automated requests, so
        this uses the API search and picks the exact match."""
        if not _USERNAME.fullmatch(username):
            raise NotFound("Not a Letterboxd username.")
        for member in await self.search_members(username, limit=20):
            if member.username.lower() == username.lower():
                return member.id
        raise NotFound("No such Letterboxd user.")

    # --- lists -------------------------------------------------------------------------

    async def get_list(self, list_id: str) -> ListSummary:
        """Raises NotFound for unknown ids (also for ids of something that is not a list)."""
        resp = await self._get(f"/list/{list_id}")
        return self._parse(ListSummary, resp.json())

    async def search_lists(self, query: str, limit: int = 10) -> list[ListSummary]:
        resp = await self._get(
            "/search",
            {
                "input": query,
                "include": "ListSearchItem",
                # Autocomplete returns no lists at all (verified against the live API).
                "searchMethod": "FullText",
                "perPage": limit,
            },
        )
        items: list[SearchItem] = self._parse(SearchResponse, resp.json()).items
        return [i.list for i in items if i.type == "ListSearchItem" and i.list]

    # --- films -------------------------------------------------------------------------

    async def get_film(self, film_id: str) -> FilmSummary:
        resp = await self._get(f"/film/{film_id}")
        return self._parse(FilmSummary, resp.json())

    async def _films(
        self,
        path: str,
        params: dict,
        limit: int | None,
        item_film: Callable[[dict], dict],
    ) -> list[FilmSummary]:
        """Follow the cursor until `limit` films (all if None) were collected."""
        films: list[FilmSummary] = []
        cursor: str | None = None
        for _ in range(MAX_PAGES):
            per_page = PER_PAGE if limit is None else min(PER_PAGE, limit - len(films))
            query = {**params, "perPage": per_page}
            if cursor:
                query["cursor"] = cursor
            resp = await self._get(path, query)
            raw = resp.json()
            page = self._parse(Page[dict], raw)
            films += [self._parse(FilmSummary, item_film(i)) for i in page.items]
            cursor = page.next
            if not cursor or (limit is not None and len(films) >= limit):
                break
        return films if limit is None else films[:limit]

    async def list_films(
        self, list_id: str, *, unwatched_by: str | None = None, limit: int | None = None
    ) -> list[FilmSummary]:
        """The films of a list in the list's order; with `unwatched_by` only those that member
        has not watched. Raises NotFound for an unknown list."""
        params = (
            {"member": unwatched_by, "memberRelationship": "NotWatched"} if unwatched_by else {}
        )
        return await self._films(f"/list/{list_id}/entries", params, limit, lambda i: i["film"])

    async def films(
        self, sort: str, *, unwatched_by: str | None = None, limit: int | None = None
    ) -> list[FilmSummary]:
        """Films in the given Letterboxd order (e.g. `FilmPopularity`); with `unwatched_by` only
        those that member has not watched."""
        params: dict = {"sort": sort}
        if unwatched_by:
            params |= {"member": unwatched_by, "memberRelationship": "NotWatched"}
        return await self._films("/films", params, limit, lambda i: i)

    async def search_films(self, query: str, limit: int = 10) -> list[FilmSummary]:
        """Films matching a title (also alternative, e.g. translated, titles), best first."""
        resp = await self._get(
            "/search", {"input": query, "include": "FilmSearchItem", "perPage": limit}
        )
        items: list[SearchItem] = self._parse(SearchResponse, resp.json()).items
        return [
            self._parse(FilmSummary, i.film) for i in items if i.type == "FilmSearchItem" and i.film
        ]

    async def watchlist(self, member_id: str) -> list[FilmSummary]:
        """All films on the member's watchlist. Raises NotFound if it cannot be read."""
        params = {"member": member_id, "memberRelationship": "InWatchlist"}
        return await self._films("/films", params, None, lambda i: i)

    async def watched(self, member_id: str) -> list[WatchedFilm]:
        """All films the member has watched, with their rating. Raises NotFound if it cannot be
        read. The rating comes with the member relationship of each film (docs/spec/
        letterboxd-api.md#watched-films-and-ratings)."""
        params = {"member": member_id, "memberRelationship": "Watched"}
        items: list[dict] = []
        cursor: str | None = None
        for _ in range(MAX_PAGES):
            query = {**params, "perPage": PER_PAGE}
            if cursor:
                query["cursor"] = cursor
            page = self._parse(Page[dict], (await self._get("/films", query)).json())
            items += page.items
            cursor = page.next
            if not cursor:
                break
        return [
            WatchedFilm(film=self._parse(FilmSummary, i), rating=self._rating_of(i, member_id))
            for i in items
        ]

    @staticmethod
    def _rating_of(item: dict, member_id: str) -> float | None:
        """The member's rating in a film item, if the item carries one."""
        for rel in item.get("relationships") or []:
            member = rel.get("member") or {}
            if member.get("id") not in (None, member_id):
                continue
            rating = (rel.get("relationship") or {}).get("rating")
            if isinstance(rating, (int, float)) and 0.5 <= rating <= 5:
                return float(rating)
        return None

    async def film_statistics(self, film_id: str) -> FilmStatistics:
        resp = await self._get(f"/film/{film_id}/statistics")
        return self._parse(FilmStatistics, resp.json())

    # --- activity ----------------------------------------------------------------------

    async def member_activity(
        self, member_id: str, *, since: datetime | None = None, limit: int = PER_PAGE
    ) -> list[ActivityItem]:
        """The member's own activity of the supported types, newest first.

        Collects pages until an item older than `since` is reached (that item is not
        returned; items created exactly at `since` are) or `limit` items were collected.
        Raises NotFound for members whose data cannot be read."""
        items: list[ActivityItem] = []
        cursor: str | None = None
        for _ in range(MAX_PAGES):
            query: dict = {
                "where": "OwnActivity",
                "include": list(ACTIVITY_TYPES),
                "perPage": min(PER_PAGE, limit - len(items)),
            }
            if cursor:
                query["cursor"] = cursor
            page = self._parse(
                Page[dict], (await self._get(f"/member/{member_id}/activity", query)).json()
            )
            for raw in page.items:
                item = self._parse(ActivityItem, raw)
                if since is not None and item.when_created < since:
                    return items
                items.append(item)
                if len(items) >= limit:
                    return items
            cursor = page.next
            if not cursor:
                break
        return items
