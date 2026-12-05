import asyncio
import os

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.engine import make_url
from sqlalchemy.ext.asyncio import create_async_engine

from letterboxd_mate import migrate
from letterboxd_mate.app import create_app
from letterboxd_mate.config import Settings

TEST_DB_URL = os.environ.get(
    "MATE_TEST_DATABASE_URL", "postgresql+asyncpg://mate:mate@localhost:5432/mate_test"
)


async def _ensure_test_db() -> None:
    """Create the test database if missing, so no Postgres init scripts are needed."""
    url = make_url(TEST_DB_URL)
    admin = create_async_engine(url.set(database="postgres"), isolation_level="AUTOCOMMIT")
    async with admin.connect() as conn:
        exists = await conn.scalar(
            text("SELECT 1 FROM pg_database WHERE datname = :n"), {"n": url.database}
        )
        if not exists:
            await conn.execute(text(f'CREATE DATABASE "{url.database}"'))
    await admin.dispose()


@pytest.fixture(scope="session", autouse=True)
def _migrated():
    asyncio.run(_ensure_test_db())
    migrate.upgrade(url=TEST_DB_URL)


@pytest.fixture
def settings() -> Settings:
    return Settings(database_url=TEST_DB_URL, public_url="http://test", auto_migrate=False)


@pytest.fixture(autouse=True)
async def _clean_db():
    engine = create_async_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "TRUNCATE tasks, worker_heartbeat, letterboxd_films, letterboxd_rankings,"
                " letterboxd_unwatched, letterboxd_film_stats, letterboxd_activity,"
                " letterboxd_activity_sync, users, sessions, invites, workspaces,"
                " workspace_members, letterboxd_users, kinoheld_cinemas, letterboxd_lists CASCADE"
            )
        )
    await engine.dispose()


@pytest.fixture
async def app(settings):
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        yield app


@pytest.fixture
async def db(app):
    async with app.state.sessionmaker() as session:
        yield session


@pytest.fixture
async def client(app):
    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://test",
        headers={"X-Mate-CSRF": "1"},
    ) as c:
        yield c
