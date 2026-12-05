import asyncio
import logging
import time

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)
from sqlalchemy.orm import DeclarativeBase


class Base(DeclarativeBase):
    pass


def make_engine(database_url: str) -> AsyncEngine:
    return create_async_engine(database_url, pool_pre_ping=True)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


log = logging.getLogger(__name__)


async def wait_for_db(engine: AsyncEngine, max_wait: float = 30, interval: float = 1) -> None:
    """Block until Postgres accepts connections (it may still be booting next to us)."""
    deadline = time.monotonic() + max_wait
    while True:
        try:
            async with engine.connect() as conn:
                await conn.execute(text("SELECT 1"))
            return
        except (OSError, SQLAlchemyError) as e:
            if time.monotonic() >= deadline:
                raise
            log.warning("Database not ready (%s), retrying...", type(e).__name__)
            await asyncio.sleep(interval)
