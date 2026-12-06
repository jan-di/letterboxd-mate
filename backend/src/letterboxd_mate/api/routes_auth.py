import logging
import uuid
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response, status
from fastapi.responses import RedirectResponse

from ..services import auth, oidc
from .deps import DB, CurrentUser, SettingsDep, client_ip, current_user, set_session_cookie
from .schemas import (
    ERRORS,
    ErrorOut,
    IdentityOut,
    InviteCheckOut,
    LoginIn,
    OidcProviderOut,
    OidcStartIn,
    OidcStartOut,
    PasswordChangeIn,
    ProfileOut,
    ProvidersOut,
    RegisterIn,
    UserOut,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/auth", tags=["auth"], responses=ERRORS)


LIMIT_PAIR = 5  # failed attempts per IP + username
LIMIT_IP = 20  # login attempts per IP
LIMIT_USER = 50  # login attempts per username from anywhere (backstop against distributed guessing)
LIMIT_INVITE = 10  # invalid invite tokens per IP
LIMIT_OIDC = 30  # started OIDC flows per IP
OIDC_COOKIE = "mate_oidc_state"  # binds a flow to the browser that started it
TOO_MANY = "Too many attempts, try later."


def _require_password_login(settings: SettingsDep) -> None:
    if not settings.password_login:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Password login is disabled.")


@router.get("/providers", response_model=ProvidersOut)
async def providers(settings: SettingsDep):
    return ProvidersOut(
        password=settings.password_login,
        oidc=OidcProviderOut(name=settings.oidc_name) if settings.oidc_enabled else None,
    )


@router.post(
    "/login",
    response_model=UserOut,
    responses={429: {"model": ErrorOut, "description": "Too many attempts"}},
)
async def login(body: LoginIn, request: Request, response: Response, db: DB, settings: SettingsDep):
    _require_password_login(settings)
    limiter = request.app.state.login_limiter
    name = body.username.strip().lower()
    ip = client_ip(request)
    pair, ip_key, user_key = f"pair:{ip}:{name}", f"ip:{ip}", f"user:{name}"
    # Check and record before verifying (no await in between), so a burst of parallel guesses
    # can't all pass the check. A successful login clears the pair counter below.
    if (
        limiter.blocked(pair, LIMIT_PAIR)
        or limiter.blocked(ip_key, LIMIT_IP)
        or limiter.blocked(user_key, LIMIT_USER)
    ):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY)
    for key in (pair, ip_key, user_key):
        limiter.record(key)

    user = await auth.authenticate(db, body.username, body.password)
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")

    limiter.reset(pair)
    token = await auth.create_session(db, user, timedelta(days=settings.session_ttl_days))
    await db.commit()
    set_session_cookie(response, settings, token)
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(request: Request, response: Response, db: DB, settings: SettingsDep):
    token = request.cookies.get(settings.session_cookie_name)
    if token:
        await auth.delete_session(db, token)
        await db.commit()
    response.delete_cookie(
        settings.session_cookie_name,
        path="/",
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
    )


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser):
    return user


def _invite_limiter(request: Request) -> tuple:
    return request.app.state.login_limiter, f"invite:{client_ip(request)}"


@router.get(
    "/invites/{token}",
    response_model=InviteCheckOut,
    responses={429: {"model": ErrorOut, "description": "Too many attempts"}},
)
async def check_invite(token: str, request: Request, db: DB):
    limiter, key = _invite_limiter(request)
    if limiter.blocked(key, LIMIT_INVITE):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY)
    valid = await auth.get_valid_invite(db, token) is not None
    if not valid:
        limiter.record(key)
    return InviteCheckOut(valid=valid)


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"model": ErrorOut, "description": "Invite invalid, expired or used"},
        409: {"model": ErrorOut, "description": "Username taken"},
        429: {"model": ErrorOut, "description": "Too many attempts"},
    },
)
async def register(
    body: RegisterIn, request: Request, response: Response, db: DB, settings: SettingsDep
):
    _require_password_login(settings)
    limiter, key = _invite_limiter(request)
    if limiter.blocked(key, LIMIT_INVITE):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY)
    try:
        user = await auth.redeem_invite(db, body.token, body.username, body.password)
    except auth.InvalidInvite as e:
        limiter.record(key)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    except auth.UsernameTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    except auth.AuthError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None

    token = await auth.create_session(db, user, timedelta(days=settings.session_ttl_days))
    await db.commit()
    set_session_cookie(response, settings, token)
    return user


# --- profile ---------------------------------------------------------------------------


@router.get("/profile", response_model=ProfileOut)
async def profile(user: CurrentUser, db: DB, settings: SettingsDep):
    identities = await auth.list_identities(db, user)
    return ProfileOut(
        username=user.username,
        has_password=user.password_hash is not None,
        password_login=settings.password_login,
        identities=[
            IdentityOut(
                id=i.id,
                provider=settings.oidc_name
                if i.issuer == (settings.oidc_issuer or "").rstrip("/")
                else i.issuer,
                created_at=i.created_at,
            )
            for i in identities
        ],
        can_connect=settings.oidc_enabled,
    )


@router.put(
    "/password",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        400: {"model": ErrorOut, "description": "Current password wrong"},
        429: {"model": ErrorOut, "description": "Too many attempts"},
    },
)
async def change_password(
    body: PasswordChangeIn, request: Request, user: CurrentUser, db: DB, settings: SettingsDep
):
    _require_password_login(settings)
    limiter = request.app.state.login_limiter
    key = f"pair:{client_ip(request)}:{user.username}"  # shares the login counter
    if limiter.blocked(key, LIMIT_PAIR):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY)
    try:
        await auth.change_password(
            db,
            user,
            body.current_password,
            body.new_password,
            keep_token=request.cookies.get(settings.session_cookie_name),
        )
    except auth.WrongPassword as e:
        limiter.record(key)
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    except auth.AuthError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    await db.commit()


@router.delete(
    "/identities/{identity_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"model": ErrorOut, "description": "No such connection"},
        409: {"model": ErrorOut, "description": "It is the only way to log in"},
    },
)
async def remove_identity(identity_id: uuid.UUID, user: CurrentUser, db: DB, settings: SettingsDep):
    try:
        found = await auth.remove_identity(db, user, identity_id, settings)
    except auth.LastLoginMethod as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    if not found:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such connection.")
    await db.commit()


# --- OIDC ------------------------------------------------------------------------------


def _oidc_client(request: Request) -> oidc.OidcClient:
    client = request.app.state.oidc
    if client is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "OIDC login is not enabled.")
    return client


@router.post(
    "/oidc/start",
    response_model=OidcStartOut,
    responses={
        400: {"model": ErrorOut, "description": "Invite invalid, expired or used"},
        404: {"model": ErrorOut, "description": "OIDC is not enabled"},
        429: {"model": ErrorOut, "description": "Too many attempts"},
        502: {"model": ErrorOut, "description": "The provider is unreachable or misconfigured"},
    },
)
async def oidc_start(
    body: OidcStartIn, request: Request, response: Response, db: DB, settings: SettingsDep
):
    """Begin an OIDC round trip; the SPA then navigates the browser to the returned URL."""
    client = _oidc_client(request)
    limiter = request.app.state.login_limiter
    key = f"oidc:{client_ip(request)}"
    if limiter.blocked(key, LIMIT_OIDC):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, TOO_MANY)
    limiter.record(key)

    user_id = invite_id = None
    if body.purpose == "connect":
        user_id = (await current_user(request, response, db, settings)).id
    elif body.purpose == "register":
        invite = await auth.get_valid_invite(db, body.invite_token or "")
        if invite is None:
            limiter.record(f"invite:{client_ip(request)}")
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "This invite is invalid or expired.")
        invite_id = invite.id
    try:
        url, state = await oidc.start_flow(
            db, client, body.purpose, next_path=body.next, user_id=user_id, invite_id=invite_id
        )
    except oidc.OidcError:
        log.exception("OIDC provider unusable")
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The login provider is not reachable."
        ) from None
    await db.commit()
    response.set_cookie(
        OIDC_COOKIE,
        state,
        max_age=int(oidc.FLOW_TTL.total_seconds()),
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",  # sent on the provider's redirect back (a top-level navigation)
        path="/api/auth/oidc",
    )
    return OidcStartOut(url=url)


def _back(path: str, settings, error: str | None = None) -> RedirectResponse:
    """Redirect to an SPA page, with an error code the SPA translates."""
    if error:
        path = f"{path.split('?')[0]}?error={error}"
    res = RedirectResponse(path, status_code=status.HTTP_303_SEE_OTHER)
    res.delete_cookie(OIDC_COOKIE, path="/api/auth/oidc", secure=settings.cookie_secure)
    return res


@router.get("/oidc/callback", include_in_schema=False)
async def oidc_callback(
    request: Request,
    db: DB,
    settings: SettingsDep,
    code: str | None = None,
    state: str | None = None,
    error: str | None = None,
):
    """Where the provider sends the browser back. Always answers with a redirect to the SPA."""
    client = _oidc_client(request)
    cookie = request.cookies.get(OIDC_COOKIE)
    # The state must be the one this browser was given when the flow started.
    if not state or not cookie or cookie != state:
        return _back("/login", settings, "oidc_failed")
    flow = await oidc.take_flow(db, state)
    await db.commit()  # a state works once, whatever happens next
    if flow is None:
        return _back("/login", settings, "oidc_failed")
    fail_to = "/profile" if flow.purpose == "connect" else "/login"
    if error or not code:
        log.info("OIDC provider returned an error: %s", error)
        return _back(fail_to, settings, "oidc_denied")

    try:
        claims = await client.exchange(code, flow.code_verifier, flow.nonce)
    except oidc.OidcError as e:
        log.warning("OIDC login failed: %s", e)
        return _back(fail_to, settings, "oidc_failed")
    issuer, subject = client.issuer, str(claims["sub"])[:255]

    try:
        if flow.purpose == "connect":
            current = await _session_user(request, db, settings)
            if current is None or current.id != flow.user_id:
                return _back("/login", settings, "oidc_failed")
            await auth.add_identity(db, current, issuer, subject)
            await db.commit()
            return _back(flow.next_path, settings)

        if flow.purpose == "register":
            if flow.invite_id is None:
                return _back("/login", settings, "oidc_failed")
            if await auth.get_user_by_identity(db, issuer, subject) is not None:
                return _back("/login", settings, "oidc_identity_taken")
            user = await auth.redeem_invite_oidc(db, flow.invite_id, issuer, subject, claims)
            auth.apply_oidc_admin(user, settings, claims, grant_only=True)
        else:
            user = await auth.get_user_by_identity(db, issuer, subject)
            if user is None:
                if not settings.oidc_registration:
                    return _back("/login", settings, "oidc_unknown_account")
                user = await auth.register_oidc(db, issuer, subject, claims)
                auth.apply_oidc_admin(user, settings, claims, grant_only=True)
            elif not user.is_active:
                return _back("/login", settings, "oidc_failed")
            else:
                auth.apply_oidc_admin(user, settings, claims, grant_only=False)
    except auth.IdentityTaken:
        return _back(fail_to, settings, "oidc_identity_taken")
    except auth.InvalidInvite:
        return _back("/login", settings, "oidc_invite_invalid")
    except auth.AuthError:
        log.warning("OIDC registration failed", exc_info=True)
        return _back("/login", settings, "oidc_failed")

    token = await auth.create_session(db, user, timedelta(days=settings.session_ttl_days))
    await db.commit()
    res = _back(flow.next_path, settings)
    set_session_cookie(res, settings, token)
    return res


async def _session_user(request: Request, db, settings):
    token = request.cookies.get(settings.session_cookie_name)
    return await auth.get_user_by_session(db, token) if token else None
