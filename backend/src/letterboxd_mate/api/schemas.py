"""Wire schemas: everything that enters or leaves the HTTP API is defined here.

Inputs are strict (no unknown fields, no type coercion). Every route declares its output model
and its error responses, so the OpenAPI document is the full contract.
"""

import uuid
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field


class Request(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class Response(BaseModel):
    model_config = ConfigDict(from_attributes=True)


# --- shared ----------------------------------------------------------------------------


class ErrorOut(Response):
    """Every non-2xx response has this shape, including validation errors."""

    detail: str


ERRORS = {
    401: {"model": ErrorOut, "description": "Not authenticated"},
    403: {"model": ErrorOut, "description": "Missing CSRF header"},
    422: {"model": ErrorOut, "description": "Invalid request"},
}


class HealthOut(Response):
    status: Literal["ok"]


# --- auth ------------------------------------------------------------------------------


class UserOut(Response):
    id: uuid.UUID
    username: str
    is_admin: bool


class LoginIn(Request):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class RegisterIn(Request):
    token: str = Field(min_length=1, max_length=200)
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class InviteCheckOut(Response):
    valid: bool


# --- workspaces ------------------------------------------------------------------------

RoleName = Literal["manager", "viewer"]


class WorkspaceIn(Request):
    name: str = Field(min_length=1, max_length=200)


class WorkspaceOut(Response):
    id: uuid.UUID
    name: str
    role: RoleName  # the requesting user's role


class MemberOut(Response):
    user_id: uuid.UUID
    username: str
    role: RoleName


class MemberIn(Request):
    username: str = Field(min_length=1, max_length=64)
    role: RoleName


class MemberRoleIn(Request):
    role: RoleName


# --- letterboxd users ------------------------------------------------------------------


class LetterboxdUserOut(Response):
    id: str  # the Letterboxd id
    username: str
    display_name: str
    avatar_url: str | None


class LetterboxdUserResolveIn(Request):
    url: str = Field(min_length=1, max_length=300)


class LetterboxdUserAddIn(Request):
    letterboxd_id: str = Field(min_length=1, max_length=32)


# --- actions and cinemas ---------------------------------------------------------------

ActionType = Literal["cinema_program"]
CompareWith = Literal["watchlist"]


class CinemaOut(Response):
    id: str  # the Kinoheld id
    name: str
    street: str
    postcode: str
    city: str
    image_url: str | None = None  # small square picture, if the cinema has its own
    distance_km: float | None = None  # only in proximity search results


class PlaceOut(Response):
    id: str
    name: str
    latitude: float
    longitude: float


class ActionOut(Response):
    id: uuid.UUID
    type: ActionType
    name: str
    enabled: bool
    compare_with: list[CompareWith]  # at least one
    cinemas: list[CinemaOut]  # sorted by name


class ActionCreateIn(Request):
    type: ActionType
    name: str = Field(min_length=1, max_length=200)


class ActionUpdateIn(Request):
    """Fields left out stay unchanged. `cinema_ids` replaces the whole cinema list."""

    name: str | None = Field(default=None, min_length=1, max_length=200)
    enabled: bool | None = None
    compare_with: list[CompareWith] | None = Field(default=None, min_length=1)
    cinema_ids: list[str] | None = Field(default=None, max_length=100)


# --- admin -----------------------------------------------------------------------------


class CacheKindOut(Response):
    kind: str
    label: str
    count: int
    ttl_seconds: int


class CachedLetterboxdUserOut(Response):
    id: str  # the Letterboxd id
    username: str
    display_name: str
    avatar_url: str | None
    fetched_at: datetime
    stale: bool  # older than its TTL
    workspace_count: int  # number of workspaces using it (never which)


class CachedLetterboxdUsersOut(Response):
    total: int  # matches of the search, across all pages
    items: list[CachedLetterboxdUserOut]


class CachedKinoheldCinemaOut(Response):
    id: str  # the Kinoheld id
    name: str
    street: str
    postcode: str
    city: str
    image_url: str | None
    fetched_at: datetime
    stale: bool  # older than its TTL
    workspace_count: int  # number of workspaces using it (never which)


class CachedKinoheldCinemasOut(Response):
    total: int  # matches of the search, across all pages
    items: list[CachedKinoheldCinemaOut]
