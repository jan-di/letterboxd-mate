from conftest import TEST_DB_URL
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from letterboxd_mate.app import create_app
from letterboxd_mate.config import Settings


async def test_startup_applies_migrations():
    engine = create_async_engine(TEST_DB_URL)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "DROP TABLE IF EXISTS worker_heartbeat, tasks, action_letterboxd_users,"
                " messages, action_user_state, telegram_pairings, channel_letterboxd_users,"
                " channels,"
                " letterboxd_films, letterboxd_rankings,"
                " letterboxd_unwatched, letterboxd_film_stats, letterboxd_activity,"
                " letterboxd_activity_sync,"
                " action_cinemas, actions,"
                " kinoheld_cinemas, letterboxd_lists,"
                " workspace_letterboxd_users, letterboxd_users,"
                " workspace_members, workspaces, oidc_flows, user_identities,"
                " sessions, invites, users,"
                " alembic_version CASCADE"
            )
        )

    app = create_app(Settings(database_url=TEST_DB_URL, password_login=True, auto_migrate=True))
    async with app.router.lifespan_context(app):
        async with engine.connect() as conn:
            assert await conn.scalar(text("SELECT count(*) FROM users")) == 0
    await engine.dispose()
