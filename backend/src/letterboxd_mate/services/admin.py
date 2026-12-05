"""Read-only browsing of the cached external data (docs/spec/admin.md).

Each cache kind is one entry in `KINDS` plus a `list_*` function; add new kinds here when a new
cache is introduced.
"""

from dataclasses import dataclass
from datetime import timedelta

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..models import LetterboxdUser, WorkspaceLetterboxdUser
from .letterboxd_users import PROFILE_TTL


@dataclass(frozen=True)
class CacheKind:
    kind: str
    label: str
    ttl: timedelta


KINDS = [CacheKind("letterboxd-users", "Letterboxd member profiles", PROFILE_TTL)]


def get_kind(kind: str) -> CacheKind | None:
    return next((k for k in KINDS if k.kind == kind), None)


async def count(db: AsyncSession, kind: CacheKind) -> int:
    # One branch per kind; only one exists so far.
    return await db.scalar(select(func.count()).select_from(LetterboxdUser)) or 0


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
