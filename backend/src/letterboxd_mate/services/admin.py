"""Read-only browsing of the cached external data (docs/spec/admin.md).

Each cache kind is one entry in `KINDS` plus a `list_*` function; add new kinds here when a new
cache is introduced.
"""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import (
    Action,
    KinoheldCinema,
    LetterboxdList,
    LetterboxdUser,
    WorkspaceLetterboxdUser,
)
from .actions import CINEMA_TTL
from .letterboxd_lists import LIST_TTL
from .letterboxd_users import PROFILE_TTL


@dataclass(frozen=True)
class CacheKind:
    kind: str
    label: str
    ttl: timedelta


KINDS = [
    CacheKind("letterboxd-users", "Letterboxd member profiles", PROFILE_TTL),
    CacheKind("kinoheld-cinemas", "Kinoheld cinemas", CINEMA_TTL),
    CacheKind("letterboxd-lists", "Letterboxd lists", LIST_TTL),
]
_MODELS = {
    "letterboxd-users": LetterboxdUser,
    "kinoheld-cinemas": KinoheldCinema,
    "letterboxd-lists": LetterboxdList,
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
    """Page of cached profiles with the number of workspaces using each, plus the total matches."""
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
        .where(WorkspaceLetterboxdUser.letterboxd_id == LetterboxdUser.id)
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
    """Page of cached cinemas with the number of workspaces using each, plus the total matches."""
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
        select(func.count(func.distinct(Action.workspace_id)))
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
    """Page of cached lists with the number of workspaces using each, plus the total matches."""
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
        select(func.count(func.distinct(Action.workspace_id)))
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
