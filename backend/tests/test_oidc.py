"""OIDC login, registration and connections against a fake provider (docs/spec/auth.md)."""

import time
from datetime import timedelta
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from conftest import TEST_DB_URL
from cryptography.hazmat.primitives.asymmetric import rsa
from pydantic import SecretStr, ValidationError
from sqlalchemy import select
from test_auth_api import PW, make_user

from letterboxd_mate.app import create_app
from letterboxd_mate.config import Settings
from letterboxd_mate.models import Invite, User
from letterboxd_mate.services import auth
from letterboxd_mate.services.oidc import OidcClient

ISSUER = "https://idp.example"
CLIENT_ID = "mate"
KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
JWK = {
    **jwt.algorithms.RSAAlgorithm.to_jwk(KEY.public_key(), as_dict=True),
    "kid": "k1",
    "use": "sig",
}


class FakeIdp:
    """Discovery, JWKS and token endpoint; `claims` is what the next token will assert."""

    def __init__(self):
        self.claims = {"sub": "sub-1", "preferred_username": "Anna.B"}
        self.nonce = None
        self.fail_token = False
        self.override = {}

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if path == "/.well-known/openid-configuration":
            return httpx.Response(
                200,
                json={
                    "issuer": ISSUER,
                    "authorization_endpoint": f"{ISSUER}/authorize",
                    "token_endpoint": f"{ISSUER}/token",
                    "jwks_uri": f"{ISSUER}/jwks",
                },
            )
        if path == "/jwks":
            return httpx.Response(200, json={"keys": [JWK]})
        if path == "/token":
            if self.fail_token:
                return httpx.Response(400, json={"error": "invalid_grant"})
            now = int(time.time())
            payload = {
                "iss": ISSUER,
                "aud": CLIENT_ID,
                "iat": now,
                "exp": now + 300,
                "nonce": self.nonce,
                **self.claims,
                **self.override,
            }
            token = jwt.encode(payload, KEY, algorithm="RS256", headers={"kid": "k1"})
            return httpx.Response(200, json={"id_token": token, "access_token": "x"})
        return httpx.Response(404)


@pytest.fixture
def idp():
    return FakeIdp()


@pytest.fixture
def settings(settings):
    return settings.model_copy(
        update=dict(
            oidc_enabled=True,
            oidc_issuer=ISSUER,
            oidc_client_id=CLIENT_ID,
            oidc_client_secret=SecretStr("secret"),
            oidc_name="Acme SSO",
        )
    )


@pytest.fixture
async def app(settings, idp):
    app = create_app(settings)
    app.state.oidc = OidcClient(
        settings, httpx.AsyncClient(transport=httpx.MockTransport(idp.handler))
    )
    async with app.router.lifespan_context(app):
        yield app


async def roundtrip(client, idp, purpose, *, invite_token=None, next="/", code="abc", **params):
    """Start a flow and let the fake provider send the browser back."""
    r = await client.post(
        "/api/auth/oidc/start",
        json={"purpose": purpose, "invite_token": invite_token, "next": next},
    )
    assert r.status_code == 200, r.text
    query = parse_qs(urlparse(r.json()["url"]).query)
    assert query["code_challenge_method"] == ["S256"]
    assert query["client_id"] == [CLIENT_ID]
    idp.nonce = query["nonce"][0]
    q = {"code": code, "state": query["state"][0], **params}
    return await client.get("/api/auth/oidc/callback", params=q)


def location(r):
    assert r.status_code == 303, r.text
    return r.headers["location"]


async def test_providers(client):
    assert (await client.get("/api/auth/providers")).json() == {
        "password": True,
        "oidc": {"name": "Acme SSO"},
    }


async def test_config_needs_a_method_and_complete_oidc(settings):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=TEST_DB_URL)  # both off by default
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=TEST_DB_URL, password_login=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None, database_url=TEST_DB_URL, oidc_enabled=True)
    Settings(database_url=TEST_DB_URL, password_login=False, oidc_enabled=True,
             oidc_issuer=ISSUER, oidc_client_id="a", oidc_client_secret="b")  # fmt: skip


async def test_login_with_connected_identity_and_redirect(client, db, idp):
    user = await make_user(db)
    await auth.add_identity(db, user, ISSUER, "sub-1")
    await db.commit()
    r = await roundtrip(client, idp, "login", next="/sets/1")
    assert location(r) == "/sets/1"
    assert (await client.get("/api/auth/me")).json()["username"] == "alice"


async def test_login_unknown_identity_does_not_create_or_link(client, db, idp):
    await make_user(db, "anna.b")  # same name as the claim: must not matter
    r = await roundtrip(client, idp, "login")
    assert location(r) == "/login?error=oidc_unknown_account"
    assert (await client.get("/api/auth/me")).status_code == 401
    assert len((await db.scalars(select(User))).all()) == 1


async def test_login_inactive_user_refused(client, db, idp):
    user = await make_user(db)
    await auth.add_identity(db, user, ISSUER, "sub-1")
    user.is_active = False
    await db.commit()
    assert location(await roundtrip(client, idp, "login")) == "/login?error=oidc_failed"


async def test_register_via_invite(client, db, idp):
    await make_user(db, "anna.b")  # taken -> suffix
    token = await auth.create_invite(db, __import__("datetime").timedelta(hours=1))
    await db.commit()
    r = await roundtrip(client, idp, "register", invite_token=token)
    assert location(r) == "/"
    me = (await client.get("/api/auth/me")).json()
    assert me["username"] == "anna.b2"
    prof = (await client.get("/api/auth/profile")).json()
    assert prof["has_password"] is False
    assert [i["provider"] for i in prof["identities"]] == ["Acme SSO"]
    # the invite is used up
    assert (await client.get(f"/api/auth/invites/{token}")).json() == {"valid": False}
    used = await db.scalar(select(Invite))
    assert used.used_by is not None


async def test_register_needs_valid_invite(client):
    r = await client.post(
        "/api/auth/oidc/start", json={"purpose": "register", "invite_token": "nope"}
    )
    assert r.status_code == 400
    r = await client.post("/api/auth/oidc/start", json={"purpose": "register"})
    assert r.status_code == 400


async def test_register_with_identity_of_existing_user_refused(client, db, idp):
    user = await make_user(db)
    await auth.add_identity(db, user, ISSUER, "sub-1")
    token = await auth.create_invite(db, __import__("datetime").timedelta(hours=1))
    await db.commit()
    r = await roundtrip(client, idp, "register", invite_token=token)
    assert location(r) == "/login?error=oidc_identity_taken"
    assert (await client.get(f"/api/auth/invites/{token}")).json() == {"valid": True}


async def test_connect_from_profile(client, db, idp):
    await make_user(db)
    await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    r = await roundtrip(client, idp, "connect", next="/profile")
    assert location(r) == "/profile"
    prof = (await client.get("/api/auth/profile")).json()
    assert prof["has_password"] and len(prof["identities"]) == 1
    # now the identity logs in
    client.cookies.clear()
    assert location(await roundtrip(client, idp, "login")) == "/"
    assert (await client.get("/api/auth/me")).json()["username"] == "alice"


async def test_connect_requires_login_and_foreign_identity_is_refused(client, db, idp):
    assert (
        await client.post("/api/auth/oidc/start", json={"purpose": "connect"})
    ).status_code == 401
    other = await make_user(db, "bob")
    await auth.add_identity(db, other, ISSUER, "sub-1")
    await make_user(db)
    await db.commit()
    await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    r = await roundtrip(client, idp, "connect", next="/profile")
    assert location(r) == "/profile?error=oidc_identity_taken"


async def test_remove_identity_keeps_one_login_method(client, db, idp, settings):
    token = await auth.create_invite(db, __import__("datetime").timedelta(hours=1))
    await db.commit()
    await roundtrip(client, idp, "register", invite_token=token)  # SSO-only user
    ident = (await client.get("/api/auth/profile")).json()["identities"][0]["id"]
    r = await client.delete(f"/api/auth/identities/{ident}")
    assert r.status_code == 409
    # With a password it is fine; another user's / unknown ids are 404.
    r = await client.put("/api/auth/password", json={"new_password": PW})
    assert r.status_code == 204
    assert (await client.delete(f"/api/auth/identities/{ident}")).status_code == 204
    assert (await client.delete(f"/api/auth/identities/{ident}")).status_code == 404


async def test_change_password_rules(client, db):
    await make_user(db)
    await client.post("/api/auth/login", json={"username": "alice", "password": PW})
    new = "another long password"
    r = await client.put(
        "/api/auth/password", json={"current_password": "wrong", "new_password": new}
    )
    assert r.status_code == 400
    r = await client.put("/api/auth/password", json={"new_password": new})
    assert r.status_code == 400  # current password is required when one exists
    r = await client.put(
        "/api/auth/password", json={"current_password": PW, "new_password": "short"}
    )
    assert r.status_code == 422
    r = await client.put("/api/auth/password", json={"current_password": PW, "new_password": new})
    assert r.status_code == 204
    assert (await client.get("/api/auth/me")).status_code == 200  # own session survives
    client.cookies.clear()
    r = await client.post("/api/auth/login", json={"username": "alice", "password": new})
    assert r.status_code == 200


async def test_state_is_bound_to_browser_and_single_use(client, db, idp):
    user = await make_user(db)
    await auth.add_identity(db, user, ISSUER, "sub-1")
    await db.commit()
    r = await client.post("/api/auth/oidc/start", json={"purpose": "login"})
    query = parse_qs(urlparse(r.json()["url"]).query)
    idp.nonce = query["nonce"][0]
    params = {"code": "abc", "state": query["state"][0]}
    # another browser (no cookie) cannot finish the flow
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=client._transport.app), base_url="http://test"
    ) as other:
        assert location(await other.get("/api/auth/oidc/callback", params=params)) == (
            "/login?error=oidc_failed"
        )
    assert location(await client.get("/api/auth/oidc/callback", params=params)) == "/"
    client.cookies.set("mate_oidc_state", query["state"][0], path="/api/auth/oidc")
    assert location(await client.get("/api/auth/oidc/callback", params=params)) == (
        "/login?error=oidc_failed"
    )


@pytest.mark.parametrize(
    "override",
    [
        {"nonce": "wrong"},
        {"aud": "someone-else"},
        {"iss": "https://evil.example"},
        {"exp": 1},
    ],
)
async def test_bad_id_tokens_are_refused(client, db, idp, override):
    user = await make_user(db)
    await auth.add_identity(db, user, ISSUER, "sub-1")
    await db.commit()
    idp.override = override
    r = await roundtrip(client, idp, "login")
    assert location(r) == "/login?error=oidc_failed"
    assert (await client.get("/api/auth/me")).status_code == 401


async def test_provider_error_and_failed_exchange(client, idp):
    r = await roundtrip(client, idp, "login", code="", error="access_denied")
    assert location(r) == "/login?error=oidc_denied"
    idp.fail_token = True
    assert location(await roundtrip(client, idp, "login")) == "/login?error=oidc_failed"


async def test_next_must_stay_in_app(client, db, idp):
    user = await make_user(db)
    await auth.add_identity(db, user, ISSUER, "sub-1")
    await db.commit()
    assert location(await roundtrip(client, idp, "login", next="//evil.example")) == "/"


async def test_password_login_can_be_disabled(settings, idp):
    settings = settings.model_copy(update=dict(password_login=False))
    app = create_app(settings)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-Mate-CSRF": "1"},
        ) as c:
            assert (await c.get("/api/auth/providers")).json()["password"] is False
            r = await c.post("/api/auth/login", json={"username": "alice", "password": PW})
            assert r.status_code == 403
            r = await c.post(
                "/api/auth/register", json={"token": "x", "username": "bob", "password": PW}
            )
            assert r.status_code == 403


async def test_oidc_disabled_by_default(settings):
    app = create_app(settings.model_copy(update=dict(oidc_enabled=False)))
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app),
            base_url="http://test",
            headers={"X-Mate-CSRF": "1"},
        ) as client_plain:
            await _oidc_disabled_checks(client_plain)


async def _oidc_disabled_checks(client_plain):
    assert (await client_plain.get("/api/auth/providers")).json() == {
        "password": True,
        "oidc": None,
    }
    assert (
        await client_plain.post("/api/auth/oidc/start", json={"purpose": "login"})
    ).status_code == 404


def configure(app, **update):
    app.state.settings = app.state.settings.model_copy(update=update)


async def test_open_registration_creates_normal_user_on_login(client, db, idp, app):
    configure(app, oidc_registration=True)
    r = await roundtrip(client, idp, "login")
    assert location(r) == "/"
    me = (await client.get("/api/auth/me")).json()
    assert (me["username"], me["is_admin"]) == ("anna.b", False)
    # The identity is now bound: a second login finds the same user.
    await client.post("/api/auth/logout")
    await roundtrip(client, idp, "login")
    assert len((await db.scalars(select(User))).all()) == 1


async def test_admin_mapping_grants_and_revokes(client, db, idp, app):
    configure(
        app, oidc_registration=True, oidc_admin_claim="groups", oidc_admin_value="mate-admins"
    )
    idp.claims["groups"] = ["staff", "mate-admins"]
    await roundtrip(client, idp, "login")
    assert (await client.get("/api/auth/me")).json()["is_admin"] is True

    await client.post("/api/auth/logout")
    idp.claims["groups"] = ["staff"]
    await roundtrip(client, idp, "login")
    assert (await client.get("/api/auth/me")).json()["is_admin"] is False


async def test_admin_mapping_accepts_string_claim(client, db, idp, app):
    configure(app, oidc_registration=True, oidc_admin_claim="role", oidc_admin_value="admin")
    idp.claims["role"] = "admin"
    await roundtrip(client, idp, "login")
    assert (await client.get("/api/auth/me")).json()["is_admin"] is True


async def test_admin_invite_is_not_revoked_by_mapping_at_registration(client, db, idp, app):
    configure(app, oidc_admin_claim="groups", oidc_admin_value="mate-admins")
    token = await auth.create_invite(db, timedelta(hours=1), is_admin=True)
    await db.commit()
    await roundtrip(client, idp, "register", invite_token=token)
    assert (await client.get("/api/auth/me")).json()["is_admin"] is True


def test_admin_mapping_needs_claim_and_value():
    with pytest.raises(ValidationError):
        Settings(
            _env_file=None, database_url=TEST_DB_URL, password_login=True, oidc_admin_claim="groups"
        )
