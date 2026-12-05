import uuid
from collections.abc import AsyncIterator
from datetime import timedelta
from typing import Annotated

from fastapi import Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from ..config import Settings
from ..kinoheld import KinoheldClient
from ..letterboxd import LetterboxdClient
from ..models import User, Workspace
from ..services import auth, workspaces


async def get_db(request: Request) -> AsyncIterator[AsyncSession]:
    # Routes commit explicitly; anything uncommitted is rolled back on close.
    async with request.app.state.sessionmaker() as session:
        yield session


def get_settings_dep(request: Request) -> Settings:
    return request.app.state.settings


DB = Annotated[AsyncSession, Depends(get_db)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


def set_session_cookie(response: Response, settings: Settings, token: str) -> None:
    response.set_cookie(
        settings.session_cookie_name,
        token,
        max_age=settings.session_ttl_days * 86400,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="lax",
        path="/",
    )


def client_ip(request: Request) -> str:
    """The peer address; behind a trusted proxy uvicorn has already applied X-Forwarded-For."""
    return request.client.host if request.client else "unknown"


async def current_user(request: Request, response: Response, db: DB, settings: SettingsDep) -> User:
    token = request.cookies.get(settings.session_cookie_name)
    if token and await auth.touch_session(db, token, timedelta(days=settings.session_ttl_days)):
        await db.commit()
        set_session_cookie(response, settings, token)  # keep the cookie in step with the session
    user = await auth.get_user_by_session(db, token) if token else None
    if user is None:
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Not authenticated")
    return user


CurrentUser = Annotated[User, Depends(current_user)]


async def admin_user(user: CurrentUser) -> User:
    if not user.is_admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requires admin rights.")
    return user


AdminUser = Annotated[User, Depends(admin_user)]


class WorkspaceAccess:
    """The workspace a request is about, plus the current user's role in it."""

    def __init__(self, workspace: Workspace, role: workspaces.Role):
        self.workspace = workspace
        self.role = role


async def workspace_access(workspace_id: uuid.UUID, user: CurrentUser, db: DB) -> WorkspaceAccess:
    try:
        workspace, role = await workspaces.get_with_role(db, workspace_id, user)
    except workspaces.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    return WorkspaceAccess(workspace, role)


async def workspace_manager(access: Annotated[WorkspaceAccess, Depends(workspace_access)]):
    if access.role != workspaces.Role.MANAGER:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Requires the manager role.")
    return access


AnyMember = Annotated[WorkspaceAccess, Depends(workspace_access)]
Manager = Annotated[WorkspaceAccess, Depends(workspace_manager)]


def letterboxd_client(request: Request) -> LetterboxdClient:
    client = request.app.state.letterboxd
    if client is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The Letterboxd integration is not configured."
        )
    return client


Letterboxd = Annotated[LetterboxdClient, Depends(letterboxd_client)]


def kinoheld_client(request: Request) -> KinoheldClient:
    return request.app.state.kinoheld


Kinoheld = Annotated[KinoheldClient, Depends(kinoheld_client)]
