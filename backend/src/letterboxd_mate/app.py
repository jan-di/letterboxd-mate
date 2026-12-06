import asyncio
import hmac
import logging
import time
from contextlib import asynccontextmanager
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, Response
from sqlalchemy import text

from . import metrics, migrate
from .api import (
    routes_actions,
    routes_admin,
    routes_auth,
    routes_channels,
    routes_letterboxd_users,
    routes_messages,
    routes_sets,
)
from .api.ratelimit import AttemptLimiter
from .api.schemas import HealthOut
from .config import Settings, get_settings
from .db import make_engine, make_sessionmaker, wait_for_db
from .kinoheld import KinoheldClient
from .letterboxd import LetterboxdClient
from .messaging.telegram_handler import make_bot
from .services.oidc import OidcClient

CSRF_HEADER = "x-mate-csrf"
SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
# Images (posters, avatars) come from external https hosts; everything else is same-origin.
CSP = (
    "default-src 'self'; img-src 'self' https: data:; style-src 'self' 'unsafe-inline'; "
    "object-src 'none'; base-uri 'self'; form-action 'self'; frame-ancestors 'none'"
)
# Swagger UI / ReDoc load their assets from a CDN and inline scripts, which the CSP would block.
NO_CSP_PATHS = {"/docs", "/redoc"}

log = logging.getLogger(__name__)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    if not settings.cookie_secure and urlparse(settings.public_url).hostname not in LOCAL_HOSTS:
        log.warning(
            "MATE_PUBLIC_URL is not https://: session cookies are sent without the Secure flag. "
            "Serve the app over HTTPS and set MATE_PUBLIC_URL accordingly."
        )

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        engine = make_engine(settings.database_url)
        await wait_for_db(engine)
        if settings.auto_migrate:
            # Alembic's env runs its own event loop, so keep it off ours.
            await asyncio.to_thread(migrate.upgrade, settings.database_url)
        app.state.engine = engine
        app.state.sessionmaker = make_sessionmaker(engine)
        yield
        await app.state.kinoheld.aclose()
        if app.state.oidc is not None:
            await app.state.oidc.aclose()
        if app.state.letterboxd is not None:
            await app.state.letterboxd.aclose()
        await engine.dispose()

    app = FastAPI(title="letterboxd-mate", lifespan=lifespan)
    app.state.settings = settings
    app.state.login_limiter = AttemptLimiter()
    app.state.oidc = OidcClient(settings) if settings.oidc_enabled else None
    app.state.kinoheld = KinoheldClient(url=settings.kinoheld_url)
    # None when no credentials are configured; routes needing it then answer 503.
    app.state.letterboxd = (
        LetterboxdClient(
            settings.letterboxd_client_id, settings.letterboxd_client_secret.get_secret_value()
        )
        if settings.letterboxd_client_id and settings.letterboxd_client_secret
        else None
    )

    # None when no token is configured: Telegram channels then cannot be added or used.
    app.state.telegram = make_bot(settings.telegram_bot_token)
    app.state.telegram_username = None  # the bot's name, asked from Telegram on first use
    app.state.channel_tests = {}  # channel id -> time of its last test message

    @app.middleware("http")
    async def csrf_guard(request: Request, call_next):
        # Cross-site forms can't set custom headers (and we serve no CORS), so requiring one on
        # state-changing API calls blocks CSRF on top of SameSite=Lax cookies.
        if (
            request.url.path.startswith("/api/")
            and request.method not in SAFE_METHODS
            and request.headers.get(CSRF_HEADER) != "1"
        ):
            return JSONResponse({"detail": "Missing CSRF header"}, status_code=403)
        return await call_next(request)

    @app.middleware("http")
    async def security_headers(request: Request, call_next):
        response = await call_next(request)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "same-origin"
        if request.url.path not in NO_CSP_PATHS:
            response.headers["Content-Security-Policy"] = CSP
        if settings.cookie_secure:
            response.headers["Strict-Transport-Security"] = "max-age=31536000"
        return response

    app.state.http_metrics = metrics.HttpMetrics()

    @app.middleware("http")
    async def count_requests(request: Request, call_next):
        started = time.perf_counter()
        status = 500
        try:
            response = await call_next(request)
            status = response.status_code
            return response
        finally:
            # The route template, never the raw path: bounded label values.
            route = request.scope.get("route")
            app.state.http_metrics.observe(
                request.method,
                getattr(route, "path", "unmatched"),
                status,
                time.perf_counter() - started,
            )

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # One error shape for the whole API: {"detail": "<field>: <message>; ..."}
        detail = "; ".join(
            f"{'.'.join(str(p) for p in e['loc'] if p != 'body')}: {e['msg']}" for e in exc.errors()
        )
        return JSONResponse({"detail": detail or "Invalid request"}, status_code=422)

    @app.get("/api/health", tags=["meta"], response_model=HealthOut, responses={})
    async def health(request: Request):
        async with request.app.state.sessionmaker() as db:
            await db.execute(text("SELECT 1"))
        return {"status": "ok"}

    if settings.metrics_token is not None:
        token = settings.metrics_token.get_secret_value().encode()

        @app.get("/metrics", include_in_schema=False)
        async def metrics_endpoint(request: Request):
            scheme, _, given = request.headers.get("authorization", "").partition(" ")
            if scheme.lower() != "bearer" or not hmac.compare_digest(given.strip().encode(), token):
                return JSONResponse(
                    {"detail": "Invalid or missing metrics token"},
                    status_code=401,
                    headers={"WWW-Authenticate": "Bearer"},
                )
            async with request.app.state.sessionmaker() as db:
                state = await metrics.collect_state(db)
            body, content_type = metrics.render(
                request.app.state.http_metrics, state, request.headers.get("accept")
            )
            return Response(
                body, media_type=content_type.split(";")[0], headers={"Content-Type": content_type}
            )

    app.include_router(routes_admin.router)
    app.include_router(routes_auth.router)
    app.include_router(routes_sets.router)
    app.include_router(routes_letterboxd_users.router)
    app.include_router(routes_actions.router)
    app.include_router(routes_channels.router)
    app.include_router(routes_messages.router)
    _mount_frontend(app, settings.static_dir)
    return app


def _mount_frontend(app: FastAPI, static_dir: Path | None) -> None:
    """Serve the built SPA, falling back to index.html for client-side routes."""
    if static_dir is None or not (static_dir / "index.html").is_file():
        return
    root = static_dir.resolve()

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str):
        if path.startswith("api/"):
            return JSONResponse({"detail": "Not found"}, status_code=404)
        candidate = (root / path).resolve()
        if path and candidate.is_file() and candidate.is_relative_to(root):
            return FileResponse(candidate)
        return FileResponse(root / "index.html")
