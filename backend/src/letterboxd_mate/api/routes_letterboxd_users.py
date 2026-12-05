import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Query, status

from ..letterboxd import (
    AuthFailed,
    InvalidRequest,
    LetterboxdError,
    MemberSummary,
    RateLimited,
)
from ..services import letterboxd_users as service
from .deps import DB, AnyMember, Letterboxd, Manager
from .schemas import (
    ERRORS,
    ErrorOut,
    LetterboxdUserAddIn,
    LetterboxdUserOut,
    LetterboxdUserResolveIn,
)

NOT_FOUND = {404: {"model": ErrorOut, "description": "Workspace or Letterboxd user not found"}}
UPSTREAM = {
    429: {"model": ErrorOut, "description": "Letterboxd rate limit hit"},
    502: {"model": ErrorOut, "description": "Letterboxd failed or is unreachable"},
    503: {"model": ErrorOut, "description": "Letterboxd integration not configured"},
}
MANAGER_ONLY = {
    **NOT_FOUND,
    **UPSTREAM,
    403: {"model": ErrorOut, "description": "Manager role required"},
}

router = APIRouter(
    prefix="/api/workspaces/{workspace_id}/letterboxd-users",
    tags=["letterboxd-users"],
    responses=ERRORS,
)


@contextmanager
def _errors() -> Iterator[None]:
    """Map service and client errors to HTTP errors."""
    try:
        yield
    except service.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    except service.AlreadyAdded as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    except (service.InvalidInput, InvalidRequest) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    except RateLimited:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Letterboxd is busy, try again in a moment."
        ) from None
    except AuthFailed:
        # Our credentials are wrong: nothing the user can fix.
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The Letterboxd integration is misconfigured."
        ) from None
    except LetterboxdError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from None


def _member_out(m: MemberSummary) -> LetterboxdUserOut:
    return LetterboxdUserOut(
        id=m.id, username=m.username, display_name=m.display_name, avatar_url=m.avatar_url
    )


@router.get("", response_model=list[LetterboxdUserOut], responses=NOT_FOUND)
async def list_letterboxd_users(workspace_id: uuid.UUID, access: AnyMember, db: DB):
    return await service.list_users(db, access.workspace)


@router.get("/search", response_model=list[LetterboxdUserOut], responses=MANAGER_ONLY)
async def search_letterboxd_users(
    workspace_id: uuid.UUID,
    access: Manager,
    client: Letterboxd,
    q: str = Query(max_length=100),
):
    with _errors():
        return [_member_out(m) for m in await service.search(client, q)]


@router.post("/resolve", response_model=LetterboxdUserOut, responses=MANAGER_ONLY)
async def resolve_letterboxd_user(
    workspace_id: uuid.UUID,
    body: LetterboxdUserResolveIn,
    access: Manager,
    db: DB,
    client: Letterboxd,
):
    """Resolve a pasted profile URL to a user for confirmation. Does not add it."""
    with _errors():
        user = await service.resolve_url(db, client, body.url)
    await db.commit()
    return user


@router.post(
    "",
    response_model=LetterboxdUserOut,
    status_code=status.HTTP_201_CREATED,
    responses={**MANAGER_ONLY, 409: {"model": ErrorOut, "description": "Already added"}},
)
async def add_letterboxd_user(
    workspace_id: uuid.UUID,
    body: LetterboxdUserAddIn,
    access: Manager,
    db: DB,
    client: Letterboxd,
):
    with _errors():
        user = await service.add_user(db, client, access.workspace, body.letterboxd_id)
    await db.commit()
    return user


@router.delete("/{letterboxd_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MANAGER_ONLY)
async def remove_letterboxd_user(
    workspace_id: uuid.UUID, letterboxd_id: str, access: Manager, db: DB
):
    with _errors():
        await service.remove_user(db, access.workspace, letterboxd_id)
    await db.commit()
