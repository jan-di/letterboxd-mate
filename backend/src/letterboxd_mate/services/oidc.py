"""OpenID Connect (authorization code flow with PKCE), see docs/spec/auth.md.

`OidcClient` talks to the provider; the functions below keep track of running flows in the
database. Callers own the transaction (commit).
"""

import base64
import hashlib
import time
import uuid
from datetime import UTC, datetime, timedelta
from urllib.parse import urlencode

import httpx
import jwt
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..models import OidcFlow
from ..security import hash_token, new_token

FLOW_TTL = timedelta(minutes=10)
DISCOVERY_TTL = 3600
# Asymmetric algorithms only: never accept "none" or a symmetric one for an ID token.
ALGORITHMS = [
    "RS256",
    "RS384",
    "RS512",
    "PS256",
    "PS384",
    "PS512",
    "ES256",
    "ES384",
    "ES512",
    "EdDSA",
]


class OidcError(Exception):
    """The provider or its response is unusable; the message is for the log, not for users."""


class OidcClient:
    def __init__(self, settings: Settings, http: httpx.AsyncClient | None = None):
        assert settings.oidc_issuer and settings.oidc_client_id and settings.oidc_client_secret
        # Providers differ in a trailing slash; identities are stored with the slash-less form.
        self.issuer = settings.oidc_issuer.rstrip("/")
        self.client_id = settings.oidc_client_id
        self.client_secret = settings.oidc_client_secret.get_secret_value()
        self.scopes = settings.oidc_scopes
        self.redirect_uri = settings.oidc_redirect_uri
        self._http = http or httpx.AsyncClient(timeout=10, follow_redirects=False)
        self._discovery: tuple[float, dict] | None = None
        self._jwks: dict | None = None

    async def aclose(self) -> None:
        await self._http.aclose()

    async def _get_json(self, url: str) -> dict:
        try:
            res = await self._http.get(url)
            res.raise_for_status()
            return res.json()
        except (httpx.HTTPError, ValueError) as e:
            raise OidcError(f"GET {url} failed: {e}") from e

    async def discovery(self) -> dict:
        if self._discovery and time.monotonic() - self._discovery[0] < DISCOVERY_TTL:
            return self._discovery[1]
        url = self.issuer.rstrip("/") + "/.well-known/openid-configuration"
        doc = await self._get_json(url)
        if str(doc.get("issuer")).rstrip("/") != self.issuer:
            raise OidcError(
                f"Issuer mismatch: configured {self.issuer!r}, got {doc.get('issuer')!r}"
            )
        for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
            if not doc.get(key):
                raise OidcError(f"Discovery document lacks {key}")
        self._discovery = (time.monotonic(), doc)
        return doc

    async def authorization_url(self, state: str, nonce: str, code_verifier: str) -> str:
        doc = await self.discovery()
        challenge = base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest())
        query = urlencode(
            {
                "response_type": "code",
                "client_id": self.client_id,
                "redirect_uri": self.redirect_uri,
                "scope": self.scopes,
                "state": state,
                "nonce": nonce,
                "code_challenge": challenge.rstrip(b"=").decode(),
                "code_challenge_method": "S256",
            }
        )
        sep = "&" if "?" in doc["authorization_endpoint"] else "?"
        return doc["authorization_endpoint"] + sep + query

    async def exchange(self, code: str, code_verifier: str, nonce: str) -> dict:
        """Trade the code for tokens and return the verified claims of the ID token."""
        doc = await self.discovery()
        try:
            res = await self._http.post(
                doc["token_endpoint"],
                data={
                    "grant_type": "authorization_code",
                    "code": code,
                    "redirect_uri": self.redirect_uri,
                    "client_id": self.client_id,
                    "client_secret": self.client_secret,
                    "code_verifier": code_verifier,
                },
            )
            res.raise_for_status()
            id_token = res.json()["id_token"]
        except (httpx.HTTPError, ValueError, KeyError) as e:
            raise OidcError(f"Token request failed: {type(e).__name__}") from e
        claims = await self._verify(id_token, doc)
        if claims.get("nonce") != nonce:
            raise OidcError("Nonce mismatch")
        return claims

    async def _signing_key(self, kid: str | None, doc: dict, *, refresh: bool):
        if self._jwks is None or refresh:
            self._jwks = await self._get_json(doc["jwks_uri"])
        keys = [k for k in self._jwks.get("keys", []) if k.get("use", "sig") == "sig"]
        match = [k for k in keys if k.get("kid") == kid] if kid else keys
        if len(match) != 1:
            return None
        return jwt.PyJWK(match[0]).key

    async def _verify(self, id_token: str, doc: dict) -> dict:
        try:
            header = jwt.get_unverified_header(id_token)
            key = await self._signing_key(header.get("kid"), doc, refresh=self._jwks is None)
            if key is None:  # the provider may have rotated its keys
                key = await self._signing_key(header.get("kid"), doc, refresh=True)
            if key is None:
                raise OidcError("No matching signing key")
            return jwt.decode(
                id_token,
                key,
                algorithms=ALGORITHMS,
                audience=self.client_id,
                issuer=doc["issuer"],
                leeway=30,
                options={"require": ["exp", "iat", "iss", "sub", "aud"]},
            )
        except jwt.PyJWTError as e:
            raise OidcError(f"Invalid ID token: {e}") from e


# --- running flows ---------------------------------------------------------------------


def safe_next_path(path: str | None) -> str:
    """Only in-app paths are accepted as redirect target (no other origins)."""
    ok = (
        bool(path)
        and path.startswith("/")
        and not path.startswith(("//", "/\\"))
        and len(path) <= 500
    )
    return path if ok and path else "/"


async def start_flow(
    db: AsyncSession,
    client: OidcClient,
    purpose: str,
    *,
    next_path: str | None = None,
    user_id: uuid.UUID | None = None,
    invite_id: uuid.UUID | None = None,
) -> tuple[str, str]:
    """Returns (provider URL to send the browser to, state for the browser-binding cookie)."""
    await db.execute(delete(OidcFlow).where(OidcFlow.expires_at < datetime.now(UTC)))
    state, nonce, verifier = new_token(), new_token(), new_token() + new_token()
    url = await client.authorization_url(state, nonce, verifier)
    db.add(
        OidcFlow(
            state_hash=hash_token(state),
            purpose=purpose,
            nonce=nonce,
            code_verifier=verifier,
            next_path=safe_next_path(next_path),
            user_id=user_id,
            invite_id=invite_id,
            expires_at=datetime.now(UTC) + FLOW_TTL,
        )
    )
    await db.flush()
    return url, state


async def take_flow(db: AsyncSession, state: str) -> OidcFlow | None:
    """Fetch and consume the flow of this state (a state works once)."""
    flow = await db.scalar(
        select(OidcFlow).where(OidcFlow.state_hash == hash_token(state)).with_for_update()
    )
    if flow is None:
        return None
    await db.delete(flow)
    await db.flush()
    return flow if flow.expires_at > datetime.now(UTC) else None
