"""Actions of a set and the Kinoheld cinema selector (docs/spec/actions.md)."""

import uuid
from collections.abc import Iterator
from contextlib import contextmanager

from fastapi import APIRouter, HTTPException, Query, Request, status

from ..kinoheld import Cinema, InvalidRequest, KinoheldError, RateLimited
from ..letterboxd import (
    AuthFailed,
    LetterboxdClient,
    LetterboxdError,
    ListSummary,
)
from ..letterboxd import InvalidRequest as LetterboxdInvalidRequest
from ..letterboxd import RateLimited as LetterboxdRateLimited
from ..models import Action, KinoheldCinema, LetterboxdList, LetterboxdUser
from ..services import actions as service
from ..services import letterboxd_lists
from .deps import DB, AnyMember, Kinoheld, Letterboxd, Manager
from .schemas import (
    ERRORS,
    ActionCreateIn,
    ActionOut,
    ActionUpdateIn,
    CinemaOut,
    ErrorOut,
    LetterboxdListOut,
    LetterboxdListResolveIn,
    LetterboxdUserOut,
    PlaceOut,
)

NOT_FOUND = {404: {"model": ErrorOut, "description": "Set, action or cinema not found"}}
UPSTREAM = {
    429: {"model": ErrorOut, "description": "Kinoheld or Letterboxd rate limit hit"},
    502: {"model": ErrorOut, "description": "Kinoheld or Letterboxd failed or is unreachable"},
    503: {"model": ErrorOut, "description": "Letterboxd integration not configured"},
}
MANAGER_ONLY = {**NOT_FOUND, 403: {"model": ErrorOut, "description": "Manager role required"}}

router = APIRouter(prefix="/api/sets/{set_id}", tags=["actions"], responses=ERRORS)


@contextmanager
def _errors() -> Iterator[None]:
    """Map service and client errors to HTTP errors."""
    try:
        yield
    except (service.NotFound, letterboxd_lists.NotFound) as e:
        raise HTTPException(status.HTTP_404_NOT_FOUND, str(e)) from None
    except service.Busy as e:
        raise HTTPException(status.HTTP_409_CONFLICT, str(e)) from None
    except (
        service.InvalidInput,
        letterboxd_lists.InvalidInput,
        InvalidRequest,
        LetterboxdInvalidRequest,
    ) as e:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, str(e)) from None
    except RateLimited, LetterboxdRateLimited:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "The service is busy, try again in a moment."
        ) from None
    except AuthFailed:
        # Our credentials are wrong: nothing the user can fix.
        raise HTTPException(
            status.HTTP_502_BAD_GATEWAY, "The Letterboxd integration is misconfigured."
        ) from None
    except LetterboxdError as e:
        raise HTTPException(status.HTTP_502_BAD_GATEWAY, str(e)) from None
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


def _list_out(lst: LetterboxdList | ListSummary) -> LetterboxdListOut:
    if isinstance(lst, ListSummary):
        return LetterboxdListOut(
            id=lst.id,
            name=lst.name,
            owner_username=lst.owner.username,
            owner_display_name=lst.owner.display_name,
            film_count=lst.film_count,
        )
    return LetterboxdListOut(
        id=lst.id,
        name=lst.name,
        owner_username=lst.owner_username,
        owner_display_name=lst.owner_display_name,
        film_count=lst.film_count,
    )


def _action_out(
    action: Action,
    cinema: KinoheldCinema | None,
    lst: LetterboxdList | None,
    users: list[LetterboxdUser] | None,
) -> ActionOut:
    # The `type: ignore`s: the database constrains these values.
    return ActionOut(
        id=action.id,
        type=action.type,  # type: ignore[arg-type]
        enabled=action.enabled,
        compare_with=action.compare_with,  # type: ignore[arg-type]
        min_rating=action.min_rating,
        cinema=_cinema_out(cinema) if cinema else None,
        activity_types=action.activity_types,  # type: ignore[arg-type]
        list=_list_out(lst) if lst else None,
        track_next_unwatched=action.track_next_unwatched,
        show_rank=action.show_rank,
        sort=action.sort,  # type: ignore[arg-type]
        limit=action.list_limit,
        last_attempt_at=action.last_attempt_at,
        last_ok=action.last_ok,
        last_error=action.last_error,
        letterboxd_users=[
            LetterboxdUserOut(
                id=u.id, username=u.username, display_name=u.display_name, avatar_url=u.avatar_url
            )
            for u in users
        ]
        if users is not None
        else None,
    )


# --- cinema selector -------------------------------------------------------------------


@router.get(
    "/cinemas/search",
    response_model=list[CinemaOut],
    responses={**MANAGER_ONLY, **UPSTREAM},
)
async def search_cinemas(
    set_id: uuid.UUID,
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
    set_id: uuid.UUID, access: Manager, client: Kinoheld, q: str = Query(max_length=100)
):
    """Cities by name or postcode: the origin for a proximity search."""
    with _errors():
        return await service.search_places(client, q)


# --- list selector ---------------------------------------------------------------------


@router.get(
    "/letterboxd-lists/search",
    response_model=list[LetterboxdListOut],
    responses={**MANAGER_ONLY, **UPSTREAM},
)
async def search_letterboxd_lists(
    set_id: uuid.UUID,
    access: Manager,
    client: Letterboxd,
    q: str = Query(max_length=100),
):
    with _errors():
        return [_list_out(x) for x in await letterboxd_lists.search(client, q)]


@router.post(
    "/letterboxd-lists/resolve",
    response_model=LetterboxdListOut,
    responses={**MANAGER_ONLY, **UPSTREAM},
)
async def resolve_letterboxd_list(
    set_id: uuid.UUID,
    body: LetterboxdListResolveIn,
    access: Manager,
    db: DB,
    client: Letterboxd,
):
    """Resolve a pasted `boxd.it` link to a list for confirmation. Does not select it."""
    with _errors():
        found = await letterboxd_lists.resolve_url(db, client, body.url)
    await db.commit()
    return _list_out(found)


# --- actions ---------------------------------------------------------------------------


async def _out(db, action: Action, users: dict | None = None) -> ActionOut:
    if users is None:
        users = await service.users_of(db, [action])
    return _action_out(
        action,
        await service.cinema_of(db, action),
        await service.list_of(db, action),
        users.get(action.id),
    )


@router.get("/actions", response_model=list[ActionOut], responses=NOT_FOUND)
async def list_actions(set_id: uuid.UUID, access: AnyMember, db: DB):
    actions = await service.list_actions(db, access.set)
    users = await service.users_of(db, actions)
    return [await _out(db, a, users) for a in actions]


@router.post(
    "/actions",
    response_model=ActionOut,
    status_code=status.HTTP_201_CREATED,
    responses={**MANAGER_ONLY, **UPSTREAM},
)
async def create_action(
    set_id: uuid.UUID,
    body: ActionCreateIn,
    access: Manager,
    db: DB,
    kinoheld: Kinoheld,
    request: Request,
):
    letterboxd: LetterboxdClient | None = request.app.state.letterboxd
    if body.type == "track_list" and letterboxd is None:
        raise HTTPException(
            status.HTTP_503_SERVICE_UNAVAILABLE, "The Letterboxd integration is not configured."
        )
    with _errors():
        action = await service.create_action(
            db,
            access.set,
            body.type,
            cinema_id=body.cinema_id,
            list_id=body.list_id,
            kinoheld=kinoheld,
            letterboxd=letterboxd,
        )
    out = await _out(db, action)
    await db.commit()
    return out


@router.patch("/actions/{action_id}", response_model=ActionOut, responses=MANAGER_ONLY)
async def update_action(
    set_id: uuid.UUID,
    action_id: uuid.UUID,
    body: ActionUpdateIn,
    access: Manager,
    db: DB,
):
    with _errors():
        action = await service.get_action(db, access.set, action_id)
        await service.update_action(
            db,
            action,
            enabled=body.enabled,
            compare_with=body.compare_with,
            activity_types=body.activity_types,
            track_next_unwatched=body.track_next_unwatched,
            show_rank=body.show_rank,
            sort=body.sort,
            limit=body.limit,
            min_rating=(
                body.min_rating if "min_rating" in body.model_fields_set else service.UNSET
            ),
            letterboxd_user_ids=(
                body.letterboxd_user_ids
                if "letterboxd_user_ids" in body.model_fields_set
                else service.UNSET
            ),
        )
    out = await _out(db, action)
    await db.commit()
    return out


@router.post(
    "/actions/{action_id}/test",
    status_code=status.HTTP_202_ACCEPTED,
    responses={
        **MANAGER_ONLY,
        409: {"model": ErrorOut, "description": "A run of the action is already queued or running"},
    },
)
async def test_action(set_id: uuid.UUID, action_id: uuid.UUID, access: Manager, db: DB):
    """Queue a test run of the saved action: it announces again what it would announce, whatever
    its state is; the messages are marked as test messages."""
    with _errors():
        action = await service.get_action(db, access.set, action_id)
        await service.request_test(db, action)
    await db.commit()


@router.delete(
    "/actions/{action_id}", status_code=status.HTTP_204_NO_CONTENT, responses=MANAGER_ONLY
)
async def delete_action(set_id: uuid.UUID, action_id: uuid.UUID, access: Manager, db: DB):
    with _errors():
        action = await service.get_action(db, access.set, action_id)
        await service.delete_action(db, action)
    await db.commit()
