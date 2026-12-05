from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Cookie, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..models import User
from ..services import auth

SESSION_COOKIE = "mate_session"


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    # Routes commit explicitly; anything uncommitted is rolled back on close.
    async with request.app.state.sessionmaker() as session:
        yield session


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


DB = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


async def current_user(
    db: DB, token: Annotated[str | None, Cookie(alias=SESSION_COOKIE)] = None
) -> User:
    user = await auth.get_user_by_session(db, token) if token else None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    return user


CurrentUser = Annotated[User, Depends(current_user)]
