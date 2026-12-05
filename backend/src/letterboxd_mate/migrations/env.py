import asyncio

from alembic import context
from sqlalchemy.ext.asyncio import create_async_engine

from letterboxd_mate import models  # noqa: F401  (registers tables on Base.metadata)
from letterboxd_mate.config import get_settings
from letterboxd_mate.db import Base

target_metadata = Base.metadata


def _do_run(connection):
    context.configure(connection=connection, target_metadata=target_metadata)
    with context.begin_transaction():
        context.run_migrations()


async def _run_online() -> None:
    url = context.config.attributes.get("url") or get_settings().database_url
    engine = create_async_engine(url)
    async with engine.connect() as conn:
        await conn.run_sync(_do_run)
    await engine.dispose()


asyncio.run(_run_online())
