from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request, Response, status

from ..services import auth
from .deps import DB, CurrentUser, SettingsDep, client_ip, set_session_cookie
from .schemas import ERRORS, ErrorOut, InviteCheckOut, LoginIn, RegisterIn, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"], responses=ERRORS)


LIMIT_PAIR = 5  # failed attempts per IP + username
LIMIT_IP = 20  # login attempts per IP
LIMIT_USER = 50  # login attempts per username from anywhere (backstop against distributed guessing)
LIMIT_INVITE = 10  # invalid invite tokens per IP
TOO_MANY = "Too many attempts, try later."


@router.post(
    "/login",
    response_model=UserOut,
    responses={429: {"model": ErrorOut, "description": "Too many attempts"}},
)
async def login(body: LoginIn, request: Request, response: Response, db: DB, settings: SettingsDep):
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
