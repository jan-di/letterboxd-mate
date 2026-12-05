"""Actions of a workspace and the Kinoheld cinema selector (docs/spec/actions.md)."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Query, status

from ..kinoheld import Cinema, InvalidRequest, KinoheldError, RateLimited
from ..models import Action, KinoheldCinema
from ..services import actions as service
from .deps import DB, AnyMember, Kinoheld, Manager
from .schemas import (
    ERRORS,
    ActionCreateIn,
    ActionOut,
    ActionUpdateIn,
    CinemaOut,
    ErrorOut,
    PlaceOut,
)

NOT_FOUND = {404: {"model": ErrorOut, "description": "Workspace, action or cinema not found"}}
UPSTREAM = {
    429: {"model": ErrorOut, "description": "Kinoheld rate limit hit"},
    502: {"model": ErrorOut, "description": "Kinoheld failed or is unreachable"},
}
MANAGER_ONLY = {**NOT_FOUND, 403: {"model": ErrorOut, "description": "Manager role required"}}

router = APIRouter(prefix="/api/workspaces/{workspace_id}", tags=["actions"], responses=ERRORS)


@contextmanager
def _errors() -> Iterator[None]:
    """Map service and client errors to HTTP errors."""
    try:
        yield
    except service.NotFound as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    except (service.InvalidInput, InvalidRequest) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    except RateLimited:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "Kinoheld is busy, try again in a moment."
        ) from None
    except KinoheldError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from None


def _cinema_out(c: KinoheldCinema) -> CinemaOut:
    return CinemaOut(
        id=c.id,
        name=c.name,
        street=c.street,
        postcode=c.postcode,
        city=c.city,
        image_url=c.image_url,
    )


def _found_out(c: Cinema, *, with_distance: bool) -> CinemaOut:
    return CinemaOut(
        id=c.id,
        name=c.name,
        street=c.street,
        postcode=c.postcode,
        city=c.city,
        image_url=c.image_url,
        distance_km=round(c.distance, 1) if with_distance and c.distance is not None else None,
    )


def _action_out(action: Action, cinemas: list[KinoheldCinema]) -> ActionOut:
    return ActionOut(
        id=action.id,
        type=action.type,  # type: ignore[arg-type]  # constrained by the database
        name=action.name,
        enabled=action.enabled,
        compare_with=action.compare_with,  # type: ignore[arg-type]  # constrained by the database
        cinemas=[_cinema_out(c) for c in cinemas],
    )


# --- cinema selector -------------------------------------------------------------------


@router.get(
    "/cinemas/search",
    response_model=list[CinemaOut],
    responses={**MANAGER_ONLY, **UPSTREAM},
)
async def search_cinemas(
    workspace_id: uuid.UUID,
    access: Manager,
    client: Kinoheld,
    q: str = Query("", max_length=100),
    latitude: float | None = None,
    longitude: float | None = None,
    radius_km: int = Query(15, description="Only with a location"),
):
    """By name (`q`), by proximity (`latitude`, `longitude`, `radius_km`), or both."""
    with _errors():
        found = await service.search_cinemas(
            client, q, latitude=latitude, longitude=longitude, radius_km=radius_km
        )
    return [_found_out(c, with_distance=latitude is not None) for c in found]


@router.get(
    "/cinemas/places",
    response_model=list[PlaceOut],
    responses={**MANAGER_ONLY, **UPSTREAM},
)
async def search_places(
    workspace_id: uuid.UUID, access: Manager, client: Kinoheld, q: str = Query(max_length=100)
):
    """Cities by name or postcode: the origin for a proximity search."""
    with _errors():
        return await service.search_places(client, q)


# --- actions ---------------------------------------------------------------------------


@router.get("/actions", response_model=list[ActionOut], responses=NOT_FOUND)
async def list_actions(workspace_id: uuid.UUID, access: AnyMember, db: DB):
    return [_action_out(a, c) for a, c in await service.list_actions(db, access.workspace)]


@router.post(
    "/actions",
    response_model=ActionOut,
    status_code=status.HTTP_201_CREATED,
    responses=MANAGER_ONLY,
)
async def create_action(workspace_id: uuid.UUID, body: ActionCreateIn, access: Manager, db: DB):
    with _errors():
        action = await service.create_action(db, access.workspace, body.type, body.name)
    await db.commit()
    return _action_out(action, [])


@router.patch(
    "/actions/{action_id}",
    response_model=ActionOut,
    responses={**MANAGER_ONLY, **UPSTREAM},
)
async def update_action(
    workspace_id: uuid.UUID,
    action_id: uuid.UUID,
    body: ActionUpdateIn,
    access: Manager,
    db: DB,
    client: Kinoheld,
):
    with _errors():
        action = await service.get_action(db, access.workspace, action_id)
        await service.update_action(
            db,
            client,
            action,
            name=body.name,
            enabled=body.enabled,
            compare_with=body.compare_with,
            cinema_ids=body.cinema_ids,
        )
    cinemas = (await service.cinemas_of(db, [action.id]))[action.id]
    out = _action_out(action, cinemas)
    await db.commit()
    return out


@router.delete(
    "/actions/{action_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MANAGER_ONLY
)
async def delete_action(workspace_id: uuid.UUID, action_id: uuid.UUID, access: Manager, db: DB):
    with _errors():
        action = await service.get_action(db, access.workspace, action_id)
        await service.delete_action(db, action)
    await db.commit()
