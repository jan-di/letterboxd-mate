"""Read-only browsing of the cached external data (docs/spec/admin.md).

Each cache kind is one entry in `KINDS` plus a `list_*` function; add new kinds here when a new
cache is introduced.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import (
    Action,
    KinoheldCinema,
    KinoheldFilmMatch,
    KinoheldProgram,
    LetterboxdActivity,
    LetterboxdActivitySync,
    LetterboxdFilm,
    LetterboxdFilmStats,
    LetterboxdList,
    LetterboxdRanking,
    LetterboxdUnwatched,
    LetterboxdUser,
    LetterboxdWatched,
    LetterboxdWatchedSync,
    LetterboxdWatchlist,
    LetterboxdWatchlistSync,
    SetLetterboxdUser,
)
from .actions import CINEMA_TTL
from .activity_cache import ACTIVITY_WINDOW
from .film_matching import NO_MATCH_RETRY
from .film_stats import STATS_TTL
from .kinoheld_programs import PROGRAM_TTL
from .letterboxd_films import FILM_TTL
from .letterboxd_lists import LIST_TTL
from .letterboxd_users import PROFILE_TTL
from .rankings import (
    FILMS_RANKING_TTL,
    LIST_RANKING_MAX_AGE,
    SHARED_WINDOW,
    UNVERSIONED_RANKING_TTL,
)
from .watched import WATCHED_TTL
from .watchlists import WATCHLIST_TTL


@dataclass(frozen=True)
class CacheKind:
    kind: str
    label: str
    ttl: timedelta


KINDS = [
    CacheKind("letterboxd-users", "Letterboxd member profiles", PROFILE_TTL),
    CacheKind("kinoheld-cinemas", "Kinoheld cinemas", CINEMA_TTL),
    CacheKind("letterboxd-lists", "Letterboxd lists", LIST_TTL),
    CacheKind("letterboxd-films", "Letterboxd films", FILM_TTL),
    CacheKind("letterboxd-film-stats", "Letterboxd film statistics", STATS_TTL),
    CacheKind("letterboxd-activity", "Letterboxd member activity", ACTIVITY_WINDOW),
    CacheKind("letterboxd-rankings", "Letterboxd rankings", FILMS_RANKING_TTL),
    CacheKind("letterboxd-unwatched", "Letterboxd next unwatched", SHARED_WINDOW),
    CacheKind("letterboxd-watchlists", "Letterboxd watchlists", WATCHLIST_TTL),
    CacheKind("letterboxd-watched", "Letterboxd watched films", WATCHED_TTL),
    CacheKind("kinoheld-programs", "Kinoheld programs", PROGRAM_TTL),
    CacheKind("kinoheld-matches", "Kinoheld film matches", NO_MATCH_RETRY),
]
_MODELS = {
    "letterboxd-users": LetterboxdUser,
    "kinoheld-cinemas": KinoheldCinema,
    "letterboxd-lists": LetterboxdList,
    "letterboxd-films": LetterboxdFilm,
    "letterboxd-film-stats": LetterboxdFilmStats,
    "letterboxd-activity": LetterboxdActivitySync,
    "letterboxd-rankings": LetterboxdRanking,
    "letterboxd-unwatched": LetterboxdUnwatched,
    "letterboxd-watchlists": LetterboxdWatchlistSync,
    "letterboxd-watched": LetterboxdWatchedSync,
    "kinoheld-programs": KinoheldProgram,
    "kinoheld-matches": KinoheldFilmMatch,
}


def get_kind(kind: str) -> CacheKind | None:
    return next((k for k in KINDS if k.kind == kind), None)


async def count(db: AsyncSession, kind: CacheKind) -> int:
    return await db.scalar(select(func.count()).select_from(_MODELS[kind.kind])) or 0


def _like(q: str) -> str:
    return f"%{q.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')}%"


async def list_letterboxd_users(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[tuple[LetterboxdUser, int]]]:
    """Page of cached profiles with the number of sets using each, plus the total matches."""
    where = []
    if q.strip():
        like = f"%{q.strip().replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')}%"
        where.append(
            or_(
                LetterboxdUser.username.ilike(like, escape="\\"),
                LetterboxdUser.display_name.ilike(like, escape="\\"),
                LetterboxdUser.id.ilike(like, escape="\\"),
            )
        )
    total = await db.scalar(select(func.count()).select_from(LetterboxdUser).where(*where)) or 0
    uses = (
        select(func.count())
        .where(SetLetterboxdUser.letterboxd_id == LetterboxdUser.id)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(LetterboxdUser, uses)
        .where(*where)
        .order_by(LetterboxdUser.username, LetterboxdUser.id)
        .limit(limit)
        .offset(offset)
    )
    return total, [(u, n) for u, n in rows.all()]


async def list_kinoheld_cinemas(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[tuple[KinoheldCinema, int]]]:
    """Page of cached cinemas with the number of sets using each, plus the total matches."""
    where = []
    if q.strip():
        like = _like(q)
        where.append(
            or_(
                KinoheldCinema.name.ilike(like, escape="\\"),
                KinoheldCinema.city.ilike(like, escape="\\"),
                KinoheldCinema.id.ilike(like, escape="\\"),
            )
        )
    total = await db.scalar(select(func.count()).select_from(KinoheldCinema).where(*where)) or 0
    uses = (
        select(func.count(func.distinct(Action.set_id)))
        .where(Action.cinema_id == KinoheldCinema.id)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(KinoheldCinema, uses)
        .where(*where)
        .order_by(KinoheldCinema.name, KinoheldCinema.id)
        .limit(limit)
        .offset(offset)
    )
    return total, [(c, n) for c, n in rows.all()]


async def list_letterboxd_lists(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[tuple[LetterboxdList, int]]]:
    """Page of cached lists with the number of sets using each, plus the total matches."""
    where = []
    if q.strip():
        like = _like(q)
        where.append(
            or_(
                LetterboxdList.name.ilike(like, escape="\\"),
                LetterboxdList.owner_username.ilike(like, escape="\\"),
                LetterboxdList.owner_display_name.ilike(like, escape="\\"),
                LetterboxdList.id.ilike(like, escape="\\"),
            )
        )
    total = await db.scalar(select(func.count()).select_from(LetterboxdList).where(*where)) or 0
    uses = (
        select(func.count(func.distinct(Action.set_id)))
        .where(Action.list_id == LetterboxdList.id)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(LetterboxdList, uses)
        .where(*where)
        .order_by(LetterboxdList.name, LetterboxdList.id)
        .limit(limit)
        .offset(offset)
    )
    return total, [(x, n) for x, n in rows.all()]


# --- kinds shown as a generic table: (key, summary, fetched_at, stale, set count) ----------

Entry = tuple[str, str, datetime, bool, int | None]


async def list_letterboxd_films(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[Entry]]:
    where = []
    if q.strip():
        like = _like(q)
        where.append(
            or_(
                LetterboxdFilm.name.ilike(like, escape="\\"),
                LetterboxdFilm.id.ilike(like, escape="\\"),
            )
        )
    total = await db.scalar(select(func.count()).select_from(LetterboxdFilm).where(*where)) or 0
    films = await db.scalars(
        select(LetterboxdFilm)
        .where(*where)
        .order_by(LetterboxdFilm.name, LetterboxdFilm.id)
        .limit(limit)
        .offset(offset)
    )
    now = datetime.now(UTC)
    return total, [
        (
            f.id,
            f"{f.name} ({f.release_year})" if f.release_year else f.name,
            f.fetched_at,
            now - f.fetched_at >= FILM_TTL,
            None,
        )
        for f in films
    ]


async def _sets_per_source(db: AsyncSession) -> dict[str, int]:
    """Sets with a track action, by unwatched-source key (`list:<id>`, `films:<sort>`)
    and by ranking key (`films:<sort>:<limit>`)."""
    rows = await db.execute(
        select(Action.type, Action.list_id, Action.sort, Action.list_limit, Action.set_id)
        .where(Action.type.in_(("track_list", "track_dynamic_list")))
        .distinct()
    )
    counts: dict[str, set] = {}
    for type_, list_id, sort, limit_, set_id in rows:
        keys = (
            [f"list:{list_id}"]
            if type_ == "track_list"
            else [f"films:{sort}", f"films:{sort}:{limit_}"]
        )
        for key in keys:
            counts.setdefault(key, set()).add(set_id)
    return {k: len(v) for k, v in counts.items()}


async def list_letterboxd_rankings(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[Entry]]:
    where = [LetterboxdRanking.key.ilike(_like(q), escape="\\")] if q.strip() else []
    total = await db.scalar(select(func.count()).select_from(LetterboxdRanking).where(*where)) or 0
    rows = await db.scalars(
        select(LetterboxdRanking)
        .where(*where)
        .order_by(LetterboxdRanking.key)
        .limit(limit)
        .offset(offset)
    )
    uses = await _sets_per_source(db)
    now = datetime.now(UTC)
    out: list[Entry] = []
    for r in rows:
        ttl = (
            FILMS_RANKING_TTL
            if not r.key.startswith("list:")
            else LIST_RANKING_MAX_AGE
            if r.version is not None
            else UNVERSIONED_RANKING_TTL
        )
        summary = f"{len(r.film_ids)} films" + (f", version {r.version}" if r.version else "")
        out.append((r.key, summary, r.fetched_at, now - r.fetched_at >= ttl, uses.get(r.key, 0)))
    return total, out


async def list_letterboxd_unwatched(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[Entry]]:
    key = LetterboxdUnwatched.source + " " + LetterboxdUnwatched.letterboxd_id
    where = [key.ilike(_like(q), escape="\\")] if q.strip() else []
    total = (
        await db.scalar(select(func.count()).select_from(LetterboxdUnwatched).where(*where)) or 0
    )
    rows = await db.scalars(
        select(LetterboxdUnwatched)
        .where(*where)
        .order_by(LetterboxdUnwatched.source, LetterboxdUnwatched.letterboxd_id)
        .limit(limit)
        .offset(offset)
    )
    uses = await _sets_per_source(db)
    now = datetime.now(UTC)
    return total, [
        (
            f"{r.source} {r.letterboxd_id}",
            f"next: {r.film_id}" if r.film_id else "has seen all",
            r.fetched_at,
            now - r.fetched_at >= SHARED_WINDOW,
            uses.get(r.source, 0),
        )
        for r in rows
    ]


async def list_letterboxd_film_stats(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[Entry]]:
    where = [LetterboxdFilmStats.film_id.ilike(_like(q), escape="\\")] if q.strip() else []
    count_stmt = select(func.count()).select_from(LetterboxdFilmStats).where(*where)
    total = await db.scalar(count_stmt) or 0
    rows = await db.scalars(
        select(LetterboxdFilmStats)
        .where(*where)
        .order_by(LetterboxdFilmStats.film_id)
        .limit(limit)
        .offset(offset)
    )
    now = datetime.now(UTC)
    return total, [
        (
            s.film_id,
            ("" if s.rating is None else f"average {s.rating:.1f}, ")
            + f"{s.watches} watches, {s.likes} likes, {s.reviews} reviews",
            s.fetched_at,
            now - s.fetched_at >= STATS_TTL,
            None,
        )
        for s in rows
    ]


async def list_letterboxd_activity(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[Entry]]:
    where = [LetterboxdActivitySync.member_id.ilike(_like(q), escape="\\")] if q.strip() else []
    count_stmt = select(func.count()).select_from(LetterboxdActivitySync).where(*where)
    total = await db.scalar(count_stmt) or 0
    items = (
        select(func.count())
        .where(LetterboxdActivity.member_id == LetterboxdActivitySync.member_id)
        .scalar_subquery()
    )
    uses = (
        select(func.count(func.distinct(SetLetterboxdUser.set_id)))
        .where(SetLetterboxdUser.letterboxd_id == LetterboxdActivitySync.member_id)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(LetterboxdActivitySync, items, uses)
        .where(*where)
        .order_by(LetterboxdActivitySync.member_id)
        .limit(limit)
        .offset(offset)
    )
    now = datetime.now(UTC)

    def newest(s: LetterboxdActivitySync) -> str:
        return s.newest_at.isoformat(timespec="seconds") if s.newest_at else "-"

    return total, [
        (
            s.member_id,
            f"{n} items, newest {newest(s)}",
            s.fetched_at,
            now - s.fetched_at >= ACTIVITY_WINDOW,
            used,
        )
        for s, n, used in rows
    ]


async def list_letterboxd_watchlists(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[Entry]]:
    where = [LetterboxdWatchlistSync.member_id.ilike(_like(q), escape="\\")] if q.strip() else []
    total = await db.scalar(select(func.count()).select_from(LetterboxdWatchlistSync).where(*where))
    films = (
        select(func.count())
        .where(LetterboxdWatchlist.member_id == LetterboxdWatchlistSync.member_id)
        .scalar_subquery()
    )
    uses = (
        select(func.count(func.distinct(SetLetterboxdUser.set_id)))
        .where(SetLetterboxdUser.letterboxd_id == LetterboxdWatchlistSync.member_id)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(LetterboxdWatchlistSync, films, uses)
        .where(*where)
        .order_by(LetterboxdWatchlistSync.member_id)
        .limit(limit)
        .offset(offset)
    )
    now = datetime.now(UTC)
    return total or 0, [
        (s.member_id, f"{n} films", s.fetched_at, now - s.fetched_at >= WATCHLIST_TTL, used)
        for s, n, used in rows
    ]


async def list_letterboxd_watched(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[Entry]]:
    where = [LetterboxdWatchedSync.member_id.ilike(_like(q), escape="\\")] if q.strip() else []
    total = await db.scalar(select(func.count()).select_from(LetterboxdWatchedSync).where(*where))
    films = (
        select(func.count())
        .where(LetterboxdWatched.member_id == LetterboxdWatchedSync.member_id)
        .scalar_subquery()
    )
    rated = (
        select(func.count())
        .where(
            LetterboxdWatched.member_id == LetterboxdWatchedSync.member_id,
            LetterboxdWatched.rating.is_not(None),
        )
        .scalar_subquery()
    )
    uses = (
        select(func.count(func.distinct(SetLetterboxdUser.set_id)))
        .where(SetLetterboxdUser.letterboxd_id == LetterboxdWatchedSync.member_id)
        .scalar_subquery()
    )
    rows = await db.execute(
        select(LetterboxdWatchedSync, films, rated, uses)
        .where(*where)
        .order_by(LetterboxdWatchedSync.member_id)
        .limit(limit)
        .offset(offset)
    )
    now = datetime.now(UTC)
    return total or 0, [
        (
            s.member_id,
            f"{n} films, {r} rated",
            s.fetched_at,
            now - s.fetched_at >= WATCHED_TTL,
            used,
        )
        for s, n, r, used in rows
    ]


async def list_kinoheld_programs(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[Entry]]:
    where = (
        [
            or_(
                KinoheldProgram.cinema_id.ilike(_like(q), escape="\\"),
                KinoheldCinema.name.ilike(_like(q), escape="\\"),
            )
        ]
        if q.strip()
        else []
    )
    base = select(KinoheldProgram, KinoheldCinema.name).join(
        KinoheldCinema, KinoheldCinema.id == KinoheldProgram.cinema_id
    )
    count_stmt = (
        select(func.count())
        .select_from(KinoheldProgram)
        .join(KinoheldCinema, KinoheldCinema.id == KinoheldProgram.cinema_id)
        .where(*where)
    )
    total = await db.scalar(count_stmt) or 0
    rows = await db.execute(
        base.where(*where)
        .order_by(KinoheldCinema.name, KinoheldProgram.cinema_id)
        .limit(limit)
        .offset(offset)
    )
    uses = dict(
        (
            await db.execute(
                select(Action.cinema_id, func.count(func.distinct(Action.set_id)))
                .where(Action.cinema_id.is_not(None))
                .group_by(Action.cinema_id)
            )
        ).all()
    )
    now = datetime.now(UTC)
    out: list[Entry] = []
    for p, name in rows:
        films = p.data.get("films", [])
        shows = sum(len(f.get("shows", [])) for f in films)
        out.append(
            (
                f"{p.cinema_id} {name}",
                f"{len(films)} films, {shows} showtimes",
                p.fetched_at,
                now - p.fetched_at >= PROGRAM_TTL,
                uses.get(p.cinema_id, 0),
            )
        )
    return total, out


async def list_kinoheld_matches(
    db: AsyncSession, *, q: str, limit: int, offset: int
) -> tuple[int, list[Entry]]:
    where = (
        [
            or_(
                KinoheldFilmMatch.movie_id.ilike(_like(q), escape="\\"),
                KinoheldFilmMatch.film_id.ilike(_like(q), escape="\\"),
                KinoheldFilmMatch.title.ilike(_like(q), escape="\\"),
            )
        ]
        if q.strip()
        else []
    )
    total = await db.scalar(select(func.count()).select_from(KinoheldFilmMatch).where(*where)) or 0
    rows = await db.scalars(
        select(KinoheldFilmMatch)
        .where(*where)
        .order_by(KinoheldFilmMatch.title, KinoheldFilmMatch.movie_id)
        .limit(limit)
        .offset(offset)
    )
    now = datetime.now(UTC)
    return total, [
        (
            f"{m.movie_id} {m.title}",
            f"Letterboxd {m.film_id} (score {m.score:.2f})" if m.film_id else "no match",
            m.fetched_at,
            m.film_id is None and now - m.fetched_at >= NO_MATCH_RETRY,  # matches never go stale
            None,
        )
        for m in rows
    ]
