from datetime import UTC, datetime, timedelta

from sqlalchemy import update

from letterboxd_mate.models import Invite
from letterboxd_mate.services import auth

PW = "correct horse battery"


async def make_user(db, name="alice", pw=PW, **kw):
    user = await auth.create_user(db, name, pw, **kw)
    await db.commit()
    return user


async def test_health(client):
    r = await client.get("/api/health")
    assert r.status_code == 200


async def test_me_requires_login(client):
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_login_me_logout(client, db):
    await make_user(db, "Alice")
    r = await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    assert r.status_code == 200
    assert r.json()["username"] == "alice"
    set_cookie = r.headers["set-cookie"].lower()
    assert "httponly" in set_cookie and "samesite=lax" in set_cookie

    assert (await client.get("/api/auth/me")).json()["username"] == "alice"

    assert (await client.post("/api/auth/logout")).status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_logout_invalidates_token_server_side(client, db):
    await make_user(db)
    r = await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    token = r.cookies["mate_session"]
    await client.post("/api/auth/logout")
    client.cookies.set("mate_session", token)  # replay the old cookie
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_wrong_password_and_unknown_user_look_the_same(client, db):
    await make_user(db)
    a = await client.post(
        "/api/auth/login", json={"username": "alice", "password": "nope-nope-nope"}
    )
    b = await client.post("/api/auth/login", json={"username": "bob", "password": "nope-nope-nope"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


async def test_inactive_user_cannot_login(client, db):
    user = await make_user(db)
    user.is_active = False
    await db.commit()
    r = await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    assert r.status_code == 401


async def test_login_throttle(client, db):
    await make_user(db)
    for _ in range(5):
        await client.post("/api/auth/login", json={"username": "alice", "password": "wrong-wrong"})
    r = await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    assert r.status_code == 429


async def test_csrf_header_required_for_post(app):
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        r = await c.post("/api/auth/login", json={"username": "a", "password": "b"})
    assert r.status_code == 403


async def test_expired_session_rejected(client, db):
    from sqlalchemy import update as upd

    from letterboxd_mate.models import Session

    await make_user(db)
    await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    await db.execute(upd(Session).values(expires_at=Session.created_at - timedelta(days=1)))
    await db.commit()
    assert (await client.get("/api/auth/me")).status_code == 401


# --- invites ---------------------------------------------------------------------------


async def test_register_with_invite_logs_in_and_is_single_use(client, db):
    token = await auth.create_invite(db, timedelta(hours=1))
    await db.commit()

    assert (await client.get(f"/api/auth/invites/{token}")).json() == {"valid": True}

    r = await client.post(
        "/api/auth/register", json={"token": token, "username": "Bob", "password": PW}
    )
    assert r.status_code == 201
    assert (await client.get("/api/auth/me")).json()["username"] == "bob"

    assert (await client.get(f"/api/auth/invites/{token}")).json() == {"valid": False}
    r2 = await client.post(
        "/api/auth/register", json={"token": token, "username": "carol", "password": PW}
    )
    assert r2.status_code == 400


async def test_register_rejects_bad_token_expired_and_weak_password(client, db):
    r = await client.post(
        "/api/auth/register", json={"token": "bogus", "username": "bob", "password": PW}
    )
    assert r.status_code == 400

    expired = await auth.create_invite(db, timedelta(hours=1))
    await db.execute(update(Invite).values(expires_at=Invite.created_at - timedelta(hours=1)))
    await db.commit()
    r = await client.post(
        "/api/auth/register", json={"token": expired, "username": "bob", "password": PW}
    )
    assert r.status_code == 400

    token = await auth.create_invite(db, timedelta(hours=1))
    await db.commit()
    r = await client.post(
        "/api/auth/register", json={"token": token, "username": "bob", "password": "short"}
    )
    assert r.status_code == 422
    r = await client.post(
        "/api/auth/register", json={"token": token, "username": "b!", "password": PW}
    )
    assert r.status_code == 422
    # Failed validation must not burn the invite.
    assert (await client.get(f"/api/auth/invites/{token}")).json() == {"valid": True}


async def test_taken_username_does_not_burn_invite(client, db):
    await make_user(db, "alice")
    token = await auth.create_invite(db, timedelta(hours=1))
    await db.commit()
    r = await client.post(
        "/api/auth/register", json={"token": token, "username": "ALICE", "password": PW}
    )
    assert r.status_code == 409
    assert (await client.get(f"/api/auth/invites/{token}")).json() == {"valid": True}
    r = await client.post(
        "/api/auth/register", json={"token": token, "username": "alice2", "password": PW}
    )
    assert r.status_code == 201


async def test_set_password_signs_out_everywhere(client, db):
    user = await make_user(db)
    await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    await auth.set_password(db, user, "a brand new password")
    await db.commit()
    assert (await client.get("/api/auth/me")).status_code == 401
    r = await client.post(
        "/api/auth/login", json={"username": "alice", "password": "a brand new password"}
    )
    assert r.status_code == 200


# --- schema strictness -----------------------------------------------------------------


async def test_unknown_fields_rejected(client):
    r = await client.post(
        "/api/auth/login", json={"username": "a", "password": "b", "is_admin": True}
    )
    assert r.status_code == 422
    assert "is_admin" in r.json()["detail"]


async def test_wrong_types_not_coerced(client):
    r = await client.post("/api/auth/login", json={"username": "a", "password": 12345678})
    assert r.status_code == 422


async def test_validation_errors_use_the_common_error_shape(client):
    r = await client.post("/api/auth/login", json={})
    assert r.status_code == 422
    assert list(r.json()) == ["detail"] and isinstance(r.json()["detail"], str)


async def test_openapi_declares_models_and_errors(client):
    spec = (await client.get("/openapi.json")).json()
    login = spec["paths"]["/api/auth/login"]["post"]["responses"]
    assert {"200", "401", "403", "422", "429"} <= set(login)
    assert spec["paths"]["/api/health"]["get"]["responses"]["200"]["content"]
    for name in ("UserOut", "ErrorOut", "LoginIn", "RegisterIn", "HealthOut"):
        assert name in spec["components"]["schemas"]


async def test_user_output_shape(client, db):
    await make_user(db)
    r = await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    assert set(r.json()) == {"id", "username", "is_admin"}  # never the password hash


# --- hardening -------------------------------------------------------------------------


async def test_parallel_guesses_cannot_exceed_the_throttle(client, db):
    import asyncio

    await make_user(db)
    rs = await asyncio.gather(
        *(
            client.post("/api/auth/login", json={"username": "alice", "password": "wrong-wrong"})
            for _ in range(12)
        )
    )
    assert sorted(r.status_code for r in rs).count(401) == 5
    assert [r.status_code for r in rs].count(429) == 7


async def test_per_ip_throttle_covers_many_usernames(client):
    codes = [
        (
            await client.post(
                "/api/auth/login", json={"username": f"user{i}", "password": "wrong-wrong"}
            )
        ).status_code
        for i in range(22)
    ]
    assert codes[:20] == [401] * 20 and codes[20:] == [429, 429]


async def test_successful_login_clears_the_pair_counter(client, db):
    await make_user(db)
    for _ in range(4):
        await client.post("/api/auth/login", json={"username": "alice", "password": "wrong-wrong"})
    assert (
        await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    ).status_code == 200
    for _ in range(4):
        await client.post("/api/auth/login", json={"username": "alice", "password": "wrong-wrong"})
    assert (
        await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    ).status_code == 200


async def test_invalid_invites_are_throttled_per_ip(client):
    codes = [(await client.get(f"/api/auth/invites/bogus{i}")).status_code for i in range(12)]
    assert codes[:10] == [200] * 10 and codes[10:] == [429, 429]


def test_limiter_memory_is_bounded():
    from letterboxd_mate.api.ratelimit import AttemptLimiter

    limiter = AttemptLimiter(max_keys=100)
    for i in range(1000):
        limiter.record(f"k{i}")
    assert len(limiter._hits) <= 100


async def test_old_password_hash_is_upgraded_on_login(client, db):
    from argon2 import PasswordHasher

    user = await make_user(db)
    user.password_hash = PasswordHasher(time_cost=1, memory_cost=8, parallelism=1).hash(PW)
    await db.commit()
    weak = user.password_hash
    assert (
        await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    ).status_code == 200
    await db.refresh(user)
    assert user.password_hash != weak


async def test_session_expiry_slides_forward(client, db):
    from sqlalchemy import select

    from letterboxd_mate.models import Session

    await make_user(db)
    await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    soon = datetime.now(UTC) + timedelta(days=3)
    await db.execute(update(Session).values(expires_at=soon))
    await db.commit()
    r = await client.get("/api/auth/me")
    assert r.status_code == 200 and "mate_session" in r.headers["set-cookie"]
    expires = await db.scalar(select(Session.expires_at))
    assert expires > soon + timedelta(days=20)


async def test_security_headers(client):
    r = await client.get("/api/health")
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["x-frame-options"] == "DENY"
    assert "frame-ancestors 'none'" in r.headers["content-security-policy"]
    assert "strict-transport-security" not in r.headers  # plain-http test deployment


async def test_https_deployment_uses_host_cookie_and_hsts(settings):
    from httpx import ASGITransport, AsyncClient

    from letterboxd_mate.app import create_app

    app = create_app(settings.model_copy(update={"public_url": "https://mate.example"}))
    async with app.router.lifespan_context(app):
        async with app.state.sessionmaker() as db:
            await make_user(db)
        async with AsyncClient(
            transport=ASGITransport(app=app),
            base_url="https://test",
            headers={"X-Mate-CSRF": "1"},
        ) as c:
            r = await c.post("/api/auth/login", json={"username": "alice", "password": PW})
    assert r.status_code == 200
    assert r.headers["set-cookie"].startswith("__Host-mate_session=")
    assert "secure" in r.headers["set-cookie"].lower()
    assert "strict-transport-security" in r.headers
