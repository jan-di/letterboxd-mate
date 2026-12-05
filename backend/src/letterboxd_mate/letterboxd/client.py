"""Async client for the Letterboxd API, see docs/spec/letterboxd-api.md.

Knows nothing about workspaces, the database or caching (docs/spec/integrations.md).
"""

import asyncio
import re
import time

import httpx
from pydantic import BaseModel, ValidationError

from .errors import (
    AuthFailed,
    InvalidRequest,
    NotFound,
    RateLimited,
    Unavailable,
)
from .models import ListSummary, MemberSummary, SearchItem, SearchResponse

DEFAULT_BASE_URL = "https://api.letterboxd.com/api/v0"
TOKEN_MARGIN = 60  # renew this many seconds before the token expires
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
                "searchMethod": "Autocomplete",
                "perPage": limit,
            },
        )
        items: list[SearchItem] = self._parse(SearchResponse, resp.json()).items
        return [i.list for i in items if i.type == "ListSearchItem" and i.list]
