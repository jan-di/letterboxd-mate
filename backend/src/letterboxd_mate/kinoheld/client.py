"""Async client for the Kinoheld GraphQL API, see docs/spec/kinoheld-api.md.

Knows nothing about sets, the database or caching (docs/spec/integrations.md).
"""

import asyncio
import time

import httpx
from pydantic import BaseModel, ValidationError

from .errors import InvalidRequest, RateLimited, Unavailable
from .models import (
    Cinema,
    CinemasResponse,
    Location,
    Place,
    PlacesResponse,
    Program,
    ProgramFilm,
    ProgramResponse,
)

DEFAULT_URL = "https://next-live.kinoheld.de/graphql"
MAX_PAGE = 100  # Kinoheld refuses larger pages
MIN_RADIUS_KM = 15  # Kinoheld refuses smaller proximity distances
MAX_PAGES = 3  # a proximity search reads at most this many pages (nearest are sorted client-side)
PROGRAM_PAGE = 50
MAX_PROGRAM_PAGES = 10
MIN_INTERVAL = 0.2  # seconds between requests: be gentle with an unofficial API

_CINEMA_FIELDS = """
  id name street postcode { postcode } city { name }
  latitude longitude distance isClosed isHidden
  heroImage { isFallback url(params: {width: 160, height: 160, fit: "crop"}) }
  thumbnailImage { isFallback url(params: {width: 160, height: 160, fit: "crop"}) }
"""

_CINEMAS = f"""
query Cinemas($search: String, $proximity: Proximity, $ids: [ID!], $first: Int!, $page: Int) {{
  cinemas(search: $search, proximity: $proximity, ids: $ids, first: $first, page: $page) {{
    paginatorInfo {{ hasMorePages }}
    data {{ {_CINEMA_FIELDS} }}
  }}
}}
"""

_PLACES = """
query Places($search: String, $first: Int!) {
  cities(search: $search, first: $first) { data { id name latitude longitude } }
}
"""

_PROGRAM = """
query Program($cinemaIds: [ID!], $first: Int!, $page: Int) {
  programByMovie(cinemaIds: $cinemaIds, excludeExpired: true, first: $first, page: $page) {
    paginatorInfo { hasMorePages }
    data {
      movie {
        id title titleOriginal productionYear released duration urlSlug
        directors { name }
      }
      showGroups {
        cinema { urlSlug city { urlSlug } }
        shows { data { beginning } }
      }
    }
  }
}
"""


class KinoheldClient:
    def __init__(
        self, *, http: httpx.AsyncClient | None = None, url: str = DEFAULT_URL, min_interval=None
    ) -> None:
        self._http = http or httpx.AsyncClient(timeout=httpx.Timeout(10.0))
        self._owns_http = http is None
        self._url = url
        self._min_interval = MIN_INTERVAL if min_interval is None else min_interval
        self._next_slot = 0.0
        self._throttle_lock = asyncio.Lock()

    async def aclose(self) -> None:
        if self._owns_http:
            await self._http.aclose()

    # --- transport ---------------------------------------------------------------------

    async def _throttle(self) -> None:
        async with self._throttle_lock:
            now = time.monotonic()
            wait = self._next_slot - now
            self._next_slot = max(now, self._next_slot) + self._min_interval
        if wait > 0:
            await asyncio.sleep(wait)

    async def _query[M: BaseModel](self, model: type[M], query: str, variables: dict) -> M:
        """Run a query and parse `data` strictly into `model`."""
        await self._throttle()
        try:
            resp = await self._http.post(self._url, json={"query": query, "variables": variables})
        except httpx.HTTPError:
            raise Unavailable("Kinoheld is not reachable.") from None
        if resp.status_code == 429:
            try:
                retry_after = float(resp.headers.get("retry-after", ""))
            except ValueError:
                retry_after = None
            raise RateLimited(retry_after=retry_after)
        if resp.status_code >= 500:
            raise Unavailable(f"Kinoheld error ({resp.status_code}).")
        try:
            body = resp.json()
        except ValueError:
            raise Unavailable("Unexpected response from Kinoheld.") from None
        if not isinstance(body, dict):
            raise Unavailable("Unexpected response from Kinoheld.")
        if body.get("errors"):
            # GraphQL-level errors come with HTTP 200 (or 400 for invalid queries).
            if any("validation" in (e.get("extensions") or {}) for e in body["errors"]):
                raise InvalidRequest("Kinoheld rejected the request.")
            raise Unavailable("Kinoheld reported an error.")
        if resp.status_code >= 400:
            raise Unavailable(f"Kinoheld error ({resp.status_code}).")
        try:
            return model.model_validate(body.get("data"))
        except ValidationError:
            raise Unavailable("Unexpected response from Kinoheld.") from None

    # --- cinemas -----------------------------------------------------------------------

    async def search_cinemas(
        self,
        query: str | None = None,
        *,
        location: Location | None = None,
        radius_km: int = MIN_RADIUS_KM,
        limit: int = 30,
    ) -> list[Cinema]:
        """Cinemas by name and/or proximity. With a location the result only holds cinemas
        within `radius_km` (Kinoheld's own radius is coarse), nearest first. Closed and hidden
        cinemas are left out."""
        if not query and location is None:
            raise InvalidRequest("Give a name or a location.")
        if location is not None and radius_km < MIN_RADIUS_KM:
            raise InvalidRequest(f"The radius must be at least {MIN_RADIUS_KM} km.")
        variables: dict = {"search": query or None, "first": MAX_PAGE}
        if location is not None:
            variables["proximity"] = {
                "location": location.model_dump(),
                "distance": radius_km,
            }
        found: list[Cinema] = []
        for page in range(1, MAX_PAGES + 1):
            res = (
                await self._query(CinemasResponse, _CINEMAS, {**variables, "page": page})
            ).cinemas
            found += res.data
            # A name-only search is already relevance-ordered: one page is plenty.
            if location is None or not res.paginator_info.has_more_pages:
                break
        cinemas = [c for c in found if not c.is_closed and not c.is_hidden]
        if location is not None:
            cinemas = [c for c in cinemas if c.distance is not None and c.distance <= radius_km]
            cinemas.sort(key=lambda c: (c.distance, c.name))
        return cinemas[:limit]

    async def get_cinemas(self, ids: list[str]) -> list[Cinema]:
        """The given cinemas. Unknown ids are silently missing from the result."""
        result: list[Cinema] = []
        for start in range(0, len(ids), MAX_PAGE):
            chunk = ids[start : start + MAX_PAGE]
            variables = {"ids": chunk, "first": MAX_PAGE}
            result += (await self._query(CinemasResponse, _CINEMAS, variables)).cinemas.data
        return result

    # --- places ------------------------------------------------------------------------

    async def search_places(self, query: str, limit: int = 8) -> list[Place]:
        """Cities by name or postcode, to get coordinates for a proximity search."""
        variables = {"search": query, "first": limit}
        return (await self._query(PlacesResponse, _PLACES, variables)).cities.data

    # --- program -----------------------------------------------------------------------

    async def get_program(self, cinema_id: str) -> Program:
        """The films of a cinema with their upcoming showtimes (a film once, with the shows of
        all its versions merged)."""
        program = Program(cinema_id=cinema_id)
        films: dict[str, ProgramFilm] = {}
        for page in range(1, MAX_PROGRAM_PAGES + 1):
            variables = {"cinemaIds": [cinema_id], "first": PROGRAM_PAGE, "page": page}
            res = (await self._query(ProgramResponse, _PROGRAM, variables)).program_by_movie
            for entry in res.data:
                m = entry.movie
                film = films.get(m.id)
                if film is None:
                    year = int(m.production_year) if (m.production_year or "").isdigit() else None
                    film = films[m.id] = ProgramFilm(
                        id=m.id,
                        title=m.title,
                        title_original=m.title_original or None,
                        year=year,
                        release_year=m.released.year if m.released else None,
                        duration=m.duration or None,
                        slug=m.url_slug,
                        directors=[d.name for d in m.directors],
                    )
                for group in entry.show_groups:
                    if group.cinema is not None:
                        program.cinema_slug = program.cinema_slug or group.cinema.url_slug
                        if group.cinema.city is not None:
                            program.city_slug = program.city_slug or group.cinema.city.url_slug
                    film.shows += [s.beginning for s in group.shows.data] if group.shows else []
            if not res.paginator_info.has_more_pages:
                break
        for film in films.values():
            film.shows = sorted(set(film.shows))
        program.films = [f for f in films.values() if f.shows]
        return program
