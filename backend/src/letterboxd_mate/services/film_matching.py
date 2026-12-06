"""Matching Kinoheld films to Letterboxd films
(docs/spec/kinoheld-api.md#matching-films-to-letterboxd).

Kinoheld gives no Letterboxd id, so a film is searched on Letterboxd by title and the results are
scored. `score` and `best_match` are pure; `match_films` adds the cache (docs/spec/caching.md).
Callers own the transaction.
"""

import logging
import re
import unicodedata
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from difflib import SequenceMatcher

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..kinoheld import ProgramFilm
from ..letterboxd import FilmSummary, LetterboxdClient
from ..models import KinoheldFilmMatch
from . import letterboxd_films

log = logging.getLogger(__name__)

NO_MATCH_RETRY = timedelta(days=7)  # a found match is kept for good
THRESHOLD = 0.7
CONFIDENT = 0.85  # a result this good makes the second search unnecessary
SEARCH_LIMIT = 10

W_YEAR, W_TITLE, W_DIRECTOR, W_RUNTIME = 0.30, 0.40, 0.25, 0.05
YEAR_SCORES = {0: 1.0, 1: 0.7, 2: 0.3, 3: 0.1}


def _now() -> datetime:
    return datetime.now(UTC)


def normalize(text: str) -> str:
    """Letters and digits only, lower case, no accents: "Amélie" and "AMELIE!" are the same."""
    folded = unicodedata.normalize("NFKD", text.casefold())
    letters = "".join(c for c in folded if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", letters).strip()


def similarity(a: str, b: str) -> float:
    a, b = normalize(a), normalize(b)
    if not a or not b:
        return 0.0
    return 1.0 if a == b else SequenceMatcher(None, a, b).ratio()


@dataclass(frozen=True)
class Score:
    total: float
    title: float
    year_diff: int | None
    director: bool

    @property
    def accepted(self) -> bool:
        return self.total >= THRESHOLD or (
            self.year_diff is not None and self.year_diff <= 1 and self.director
        )


def _titles(film: FilmSummary) -> list[str]:
    return [t for t in (film.name, film.original_name, *film.alternative_names) if t]


def score(wanted: ProgramFilm, candidate: FilmSummary) -> Score:
    """How well a Letterboxd film fits a Kinoheld film: a weighted mean of the signals both
    sides have (a missing one is skipped, not punished)."""
    parts: list[tuple[float, float]] = []  # (weight, value)

    title = max(
        (
            similarity(w, c)
            for w in (wanted.title, wanted.title_original)
            if w
            for c in _titles(candidate)
        ),
        default=0.0,
    )
    parts.append((W_TITLE, title))

    year_diff = None
    years = [y for y in (wanted.year, wanted.release_year) if y]
    if years and candidate.release_year:
        year_diff = min(abs(candidate.release_year - y) for y in years)
        parts.append((W_YEAR, YEAR_SCORES.get(year_diff, 0.0)))

    director = False
    if wanted.directors and candidate.directors:
        theirs = {normalize(d.name) for d in candidate.directors}
        director = any(normalize(d) in theirs for d in wanted.directors)
        parts.append((W_DIRECTOR, 1.0 if director else 0.0))

    if wanted.duration and candidate.run_time:
        diff = abs(wanted.duration - candidate.run_time)
        parts.append((W_RUNTIME, 1.0 if diff <= 3 else 0.5 if diff <= 10 else 0.0))

    weight = sum(w for w, _ in parts)
    return Score(sum(w * v for w, v in parts) / weight, title, year_diff, director)


def best_match(
    wanted: ProgramFilm, candidates: list[FilmSummary]
) -> tuple[FilmSummary, Score] | None:
    """The best accepted candidate, if any."""
    scored = sorted(((score(wanted, c), c) for c in candidates), key=lambda x: -x[0].total)
    for s, c in scored:
        if s.accepted:
            return c, s
    return None


def _without_subtitle(title: str) -> str | None:
    """The title before its last colon ("Heat: Live Viewing" -> "Heat"), if that is something."""
    head = title.rsplit(":", 1)[0].strip()
    return head if head != title and len(normalize(head)) >= 3 else None


async def find(client: LetterboxdClient, wanted: ProgramFilm) -> tuple[FilmSummary, Score] | None:
    """Search Letterboxd for the film: by its original title, then (unless that was already
    convincing) by its title. Letterboxd's search needs every word to occur in a title, so if
    that found nothing acceptable, the titles are tried again without a subtitle ("...: Live
    Viewing", an addition of the cinema that Letterboxd's title does not have)."""
    queries = list(dict.fromkeys(q for q in (wanted.title_original, wanted.title) if q))
    seen: dict[str, FilmSummary] = {}
    result = None
    for query in queries:
        for film in await client.search_films(query, limit=SEARCH_LIMIT):
            seen.setdefault(film.id, film)
        result = best_match(wanted, list(seen.values()))
        if result and result[1].total >= CONFIDENT:
            return result
    if result is None:
        shorter = [h for q in queries if (h := _without_subtitle(q))]
        for query in dict.fromkeys(q for q in shorter if q not in queries):
            for film in await client.search_films(query, limit=SEARCH_LIMIT):
                seen.setdefault(film.id, film)
            result = best_match(wanted, list(seen.values()))
            if result:
                break
    return result


async def match_films(
    db: AsyncSession, client: LetterboxdClient, films: list[ProgramFilm]
) -> dict[str, str | None]:
    """Kinoheld film id -> Letterboxd film id (None: no match), searching only what the cache
    does not know. Matches of films that were found are stored with the film's details."""
    ids = [f.id for f in films]
    cached = {
        m.movie_id: m
        for m in await db.scalars(
            select(KinoheldFilmMatch).where(KinoheldFilmMatch.movie_id.in_(ids))
        )
    }
    now = _now()
    result: dict[str, str | None] = {}
    for film in films:
        row = cached.get(film.id)
        if row is not None and (row.film_id or now - row.fetched_at < NO_MATCH_RETRY):
            result[film.id] = row.film_id
            continue
        found = await find(client, film)
        if found:
            await letterboxd_films.store(db, [found[0]])
            log.info(
                "Kinoheld film %r matched to %s (%.2f)", film.title, found[0].id, found[1].total
            )
        else:
            log.info("Kinoheld film %r: no Letterboxd match", film.title)
        values = {
            "movie_id": film.id,
            "title": film.title[:300],
            "film_id": found[0].id if found else None,
            "score": found[1].total if found else None,
            "fetched_at": now,
        }
        stmt = insert(KinoheldFilmMatch).values(**values)
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=[KinoheldFilmMatch.movie_id],
                set_={k: v for k, v in values.items() if k != "movie_id"},
            )
        )
        result[film.id] = values["film_id"]
    return result
