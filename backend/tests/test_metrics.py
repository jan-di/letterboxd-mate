from datetime import UTC, datetime

import pytest
from httpx import ASGITransport, AsyncClient
from pydantic import SecretStr

from letterboxd_mate.app import create_app
from letterboxd_mate.services import tasks as svc


@pytest.fixture
def settings(settings):
    return settings.model_copy(update={"metrics_token": SecretStr("s3cret")})


async def test_disabled_without_token(client, settings):
    app = create_app(settings.model_copy(update={"metrics_token": None}))
    async with app.router.lifespan_context(app):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
            # Not a route: the SPA fallback does not exist either without a static dir.
            assert (await c.get("/metrics")).status_code == 404


@pytest.mark.parametrize("header", [None, "Bearer wrong", "Basic s3cret", "s3cret"])
async def test_requires_token(client, header):
    r = await client.get("/metrics", headers={"Authorization": header} if header else {})
    assert r.status_code == 401
    assert r.headers["www-authenticate"] == "Bearer"


async def test_exposes_state_and_requests(client, db):
    await client.get("/api/health")
    await svc.beat(db, datetime.now(UTC), None)
    await db.commit()

    r = await client.get("/metrics", headers={"Authorization": "Bearer s3cret"})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/plain")
    body = r.text
    assert "mate_db_up 1.0" in body
    assert "mate_worker_up 1.0" in body
    assert 'mate_tasks{queue="default",status="pending"} 0.0' in body
    assert 'mate_http_requests_total{method="GET",route="/api/health",status="200"} 1.0' in body


async def test_openmetrics_negotiation(client):
    r = await client.get(
        "/metrics",
        headers={
            "Authorization": "Bearer s3cret",
            "Accept": "application/openmetrics-text; version=1.0.0",
        },
    )
    assert r.headers["content-type"].startswith("application/openmetrics-text")
    assert r.text.rstrip().endswith("# EOF")


async def test_worker_down_without_heartbeat(client):
    r = await client.get("/metrics", headers={"Authorization": "Bearer s3cret"})
    assert "mate_worker_up 0.0" in r.text
