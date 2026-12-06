"""Cinema programs, cached globally (docs/spec/caching.md). Callers own the transaction."""

import logging
from datetime import UTC, datetime, timedelta

from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..kinoheld import KinoheldClient, KinoheldError, Program
from ..models import KinoheldProgram

log = logging.getLogger(__name__)

PROGRAM_TTL = timedelta(hours=6)


def _now() -> datetime:
    return datetime.now(UTC)


async def get(db: AsyncSession, client: KinoheldClient, cinema_id: str) -> Program:
    """The cinema's program (the cinema must be cached). Refetched when older than PROGRAM_TTL; a
    stale copy is used if that fails."""
    cached = await db.get(KinoheldProgram, cinema_id)
    if cached is not None and _now() - cached.fetched_at < PROGRAM_TTL:
        return Program.model_validate(cached.data)
    try:
        program = await client.get_program(cinema_id)
    except KinoheldError:
        if cached is None:
            raise
        log.warning("Program of cinema %s could not be refreshed, using the cached one", cinema_id)
        return Program.model_validate(cached.data)
    values = {
        "cinema_id": cinema_id,
        "data": program.model_dump(mode="json"),
        "fetched_at": _now(),
    }
    stmt = insert(KinoheldProgram).values(**values)
    await db.execute(
        stmt.on_conflict_do_update(
            index_elements=[KinoheldProgram.cinema_id],
            set_={k: v for k, v in values.items() if k != "cinema_id"},
        )
    )
    return program
