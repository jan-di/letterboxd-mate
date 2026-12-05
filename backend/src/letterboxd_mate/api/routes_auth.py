from datetime import timedelta
from typing import Annotated

from fastapi import APIRouter, Cookie, HTTPException, Request, Response, status

from ..services import auth
from .deps import DB, SESSION_COOKIE, CurrentUser, SettingsDep
from .schemas import ERRORS, ErrorOut, InviteCheckOut, LoginIn, RegisterIn, UserOut

router = APIRouter(prefix="/api/auth", tags=["auth"], responses=ERRORS)


def _set_cookie(response: Response, settings: SettingsDep, token: str) -> None:
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=settings.session_ttl_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


@router.post(
    "/login",
    response_model=UserOut,
    responses={429: {"model": ErrorOut, "description": "Too many attempts"}},
)
async def login(body: LoginIn, request: Request, response: Response, db: DB, settings: SettingsDep):
    throttle = request.app.state.login_throttle
    key = body.username.strip().lower()
    if throttle.blocked(key):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many attempts, try later.")

    user = await auth.authenticate(db, body.username, body.password)
    if user is None:
        throttle.record_failure(key)
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Invalid username or password")

    throttle.reset(key)
    token = await auth.create_session(db, user, timedelta(days=settings.session_ttl_days))
    await db.commit()
    _set_cookie(response, settings, token)
    return user


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
async def logout(
    response: Response, db: DB, token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None
):
    if token:
        await auth.delete_session(db, token)
        await db.commit()
    response.delete_cookie(SESSION_COOKIE, path="/")


@router.get("/me", response_model=UserOut)
async def me(user: CurrentUser):
    return user


@router.get("/invites/{token}", response_model=InviteCheckOut)
async def check_invite(token: str, db: DB):
    return InviteCheckOut(valid=await auth.get_valid_invite(db, token) is not None)


@router.post(
    "/register",
    response_model=UserOut,
    status_code=status.HTTP_201_CREATED,
    responses={
        400: {"model": ErrorOut, "description": "Invite invalid, expired or used"},
        409: {"model": ErrorOut, "description": "Username taken"},
    },
)
async def register(body: RegisterIn, response: Response, db: DB, settings: SettingsDep):
    try:
        user = await auth.redeem_invite(db, body.token, body.username, body.password)
    except auth.InvalidInvite as e:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, str(e)) from None
    except auth.UsernameTaken as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    except auth.AuthError as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None

    token = await auth.create_session(db, user, timedelta(days=settings.session_ttl_days))
    await db.commit()
    _set_cookie(response, settings, token)
    return user
