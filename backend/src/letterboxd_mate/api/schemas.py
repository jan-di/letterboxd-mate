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


class OidcProviderOut(Response):
    name: str


class ProvidersOut(Response):
    """The enabled login methods (docs/spec/auth.md)."""

    password: bool
    oidc: OidcProviderOut | None


class IdentityOut(Response):
    id: uuid.UUID
    provider: str  # the configured provider's name, or its issuer if that has changed
    created_at: datetime


class ProfileOut(Response):
    username: str
    has_password: bool
    password_login: bool  # whether a password can be used (set/changed) right now
    identities: list[IdentityOut]
    can_connect: bool  # OIDC is enabled


class PasswordChangeIn(Request):
    current_password: str | None = Field(default=None, max_length=256)
    new_password: str = Field(min_length=1, max_length=256)


class OidcStartIn(Request):
    purpose: Literal["login", "register", "connect"]
    invite_token: str | None = Field(default=None, max_length=200)  # for "register"
    next: str | None = Field(default=None, max_length=500)  # where to go afterwards


class OidcStartOut(Response):
    url: str  # where to send the browser


# --- sets ------------------------------------------------------------------------

RoleName = Literal["manager", "viewer"]


class SetIn(Request):
    name: str = Field(min_length=1, max_length=200)


class SetOut(Response):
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

ActionType = Literal["cinema_program", "activity", "track_list", "track_dynamic_list"]
CompareWith = Literal["watchlist", "watched"]
ActivityType = Literal["diary", "review", "watchlist", "like", "rating"]
ListSort = Literal[
    "film_name",
    "release_latest",
    "release_earliest",
    "rating_high",
    "rating_low",
    "duration_longest",
    "duration_shortest",
    "popularity",
    "popularity_week",
    "popularity_month",
    "popularity_year",
]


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


class LetterboxdListOut(Response):
    id: str  # the Letterboxd id
    name: str
    owner_username: str
    owner_display_name: str
    film_count: int


class ActionOut(Response):
    """Settings that do not belong to the action's type are null."""

    id: uuid.UUID
    type: ActionType
    enabled: bool
    compare_with: list[CompareWith] | None  # cinema_program
    min_rating: float | None  # cinema_program: stars a watched film needs; null: any
    cinema: CinemaOut | None  # cinema_program
    activity_types: list[ActivityType] | None  # activity
    list: LetterboxdListOut | None  # track_list
    track_next_unwatched: bool | None  # track_list, track_dynamic_list
    show_rank: bool | None  # track_list, track_dynamic_list
    sort: ListSort | None  # track_dynamic_list
    limit: int | None  # track_dynamic_list
    letterboxd_users: list[LetterboxdUserOut] | None  # null: all users; may be empty
    last_attempt_at: datetime | None  # the latest run; null: none yet
    last_ok: bool | None
    last_error: str | None  # if it failed


class ActionCreateIn(Request):
    """`cinema_id` is required for `cinema_program` and `list_id` for `track_list`; the other
    types take neither."""

    type: ActionType
    cinema_id: str | None = Field(default=None, min_length=1, max_length=32)
    list_id: str | None = Field(default=None, min_length=1, max_length=32)


class ActionUpdateIn(Request):
    """Fields left out stay unchanged. The cinema and the list cannot be changed.

    `letterboxd_user_ids`: a list restricts the action to those users of the set, an
    explicit `null` uses all of them again. `min_rating` (0.5-5, half steps): an explicit `null`
    removes the minimum."""

    letterboxd_user_ids: list[str] | None = Field(default=None, min_length=1, max_length=500)
    enabled: bool | None = None
    compare_with: list[CompareWith] | None = None
    min_rating: float | None = Field(default=None, ge=0.5, le=5)
    activity_types: list[ActivityType] | None = None
    track_next_unwatched: bool | None = None
    show_rank: bool | None = None
    sort: ListSort | None = None
    limit: int | None = Field(default=None, ge=1, le=1000)


class LetterboxdListResolveIn(Request):
    url: str = Field(min_length=1, max_length=300)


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
    set_count: int  # number of sets using it (never which)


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
    set_count: int  # number of sets using it (never which)


class CachedKinoheldCinemasOut(Response):
    total: int  # matches of the search, across all pages
    items: list[CachedKinoheldCinemaOut]


class CachedLetterboxdListOut(Response):
    id: str  # the Letterboxd id
    name: str
    owner_username: str
    owner_display_name: str
    film_count: int
    fetched_at: datetime
    stale: bool  # older than its TTL
    set_count: int  # number of sets using it (never which)


class CachedLetterboxdListsOut(Response):
    total: int  # matches of the search, across all pages
    items: list[CachedLetterboxdListOut]


class CachedEntryOut(Response):
    """A cache entry of a kind without its own page (docs/spec/admin.md)."""

    key: str
    summary: str
    fetched_at: datetime
    stale: bool  # older than its TTL
    set_count: int | None  # number of sets using it (never which); None: n/a


class CachedEntriesOut(Response):
    total: int  # matches of the search, across all pages
    items: list[CachedEntryOut]


# --- admin: users and invites -----------------------------------------------------------


class AdminUserOut(Response):
    id: uuid.UUID
    username: str
    is_admin: bool
    is_active: bool
    created_at: datetime


class InviteCreateIn(Request):
    note: str | None = Field(default=None, max_length=200)
    hours: int | None = Field(default=None, ge=1, le=24 * 365)
    is_admin: bool = False


class InviteCreatedOut(Response):
    url: str
    expires_at: datetime
    is_admin: bool


# --- admin: tasks ------------------------------------------------------------------------

TaskStatus = Literal["pending", "running", "done", "failed"]


class TaskOut(Response):
    """No payload and no Set reference on purpose (docs/spec/admin.md)."""

    id: uuid.UUID
    queue: str
    type: str
    status: TaskStatus
    attempts: int
    max_attempts: int
    created_at: datetime
    run_at: datetime
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None


class TasksOut(Response):
    total: int  # matches of the filter, across all pages
    items: list[TaskOut]


class WorkerOut(Response):
    alive: bool  # last heartbeat at most 60 s old
    started_at: datetime
    last_seen: datetime
    current_task: str | None  # type of the task being run right now


class TaskSummaryOut(Response):
    counts: dict[TaskStatus, int]
    queues: list[str]
    worker: WorkerOut | None  # None: the worker never started


# --- messages (the app feed) -----------------------------------------------------------


class MessageOut(Response):
    id: uuid.UUID
    type: str
    version: int
    payload: dict  # the message type's data (docs/spec/channels.md#message-types)
    test: bool  # from a test run of an action
    created_at: datetime


class MessagesOut(Response):
    items: list[MessageOut]
    next_cursor: str | None  # pass as `before` for the next, older page


# --- channels --------------------------------------------------------------------------


class ChannelOut(Response):
    id: uuid.UUID
    type: Literal["telegram"]
    title: str  # Telegram: the group's title or the person's name
    chat_type: str | None  # Telegram: private, group or supergroup
    # The latest attempt to send something through the channel (null: none yet) and its result.
    last_attempt_at: datetime | None
    last_ok: bool | None
    last_error: str | None  # if it failed
    enabled: bool
    language: Literal["en", "de"] | None  # the language of its messages; null: no choice
    letterboxd_users: list[LetterboxdUserOut] | None  # null: all users; may be empty


class ChannelUpdateIn(Request):
    """Fields left out stay unchanged. `letterboxd_user_ids`: a list restricts the channel to
    those users of the set, an explicit `null` uses all of them again."""

    enabled: bool | None = None
    language: Literal["en", "de"] | None = None
    letterboxd_user_ids: list[str] | None = Field(default=None, min_length=1, max_length=500)


class ChannelsOut(Response):
    telegram_configured: bool  # false: no bot token, Telegram channels cannot be added
    items: list[ChannelOut]


class PairingCreateIn(Request):
    chat: Literal["private", "group"]


class PairingOut(Response):
    """`url` opens Telegram; `command` is what to send manually. Both contain the code, which is
    only returned when the pairing is created."""

    id: uuid.UUID
    chat: Literal["private", "group"]
    bot_username: str  # the bot's name without "@", to find it in Telegram if the link fails
    url: str
    command: str
    expires_at: datetime


class PairingStatusOut(Response):
    status: Literal["waiting", "done", "expired"]
    error: str | None  # why the chat could not be connected yet (status waiting)
    channel: ChannelOut | None  # status done
    expires_at: datetime
