import uuid
from datetime import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.sql import expression

from .db import Base


class User(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    username: Mapped[str] = mapped_column(String(32), unique=True)  # stored lowercase
    # None: the user has no password (e.g. registered via OIDC), see docs/spec/auth.md.
    password_hash: Mapped[str | None] = mapped_column(String(255))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class UserIdentity(Base):
    """An OIDC identity (issuer + subject) connected to a user, see docs/spec/auth.md."""

    __tablename__ = "user_identities"
    __table_args__ = (UniqueConstraint("issuer", "subject"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    issuer: Mapped[str] = mapped_column(String(500))
    subject: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class OidcFlow(Base):
    """A running OIDC login/register/connect round trip. Only the hash of `state` is stored."""

    __tablename__ = "oidc_flows"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    state_hash: Mapped[str] = mapped_column(String(64), unique=True)
    purpose: Mapped[str] = mapped_column(String(10))  # login | register | connect
    nonce: Mapped[str] = mapped_column(String(64))
    code_verifier: Mapped[str] = mapped_column(String(128))
    next_path: Mapped[str] = mapped_column(String(500), default="/")
    user_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    invite_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("invites.id", ondelete="CASCADE")
    )
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Session(Base):
    """Login session. Only the SHA-256 of the cookie token is stored."""

    __tablename__ = "sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class Invite(Base):
    """One-time registration invite. Only the SHA-256 of the link token is stored."""

    __tablename__ = "invites"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True)
    note: Mapped[str | None] = mapped_column(String(200))
    is_admin: Mapped[bool] = mapped_column(
        Boolean, default=False, server_default=expression.false()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    used_by: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), default=None
    )


class FilmSet(Base):
    """Central entity, see docs/spec/set.md. Owns everything configured inside it."""

    __tablename__ = "sets"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(80))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SetMember(Base):
    """An app user's role in a set. Roles: see `services.sets.Role`."""

    __tablename__ = "set_members"
    __table_args__ = (CheckConstraint("role IN ('manager', 'viewer')", name="ck_member_role"),)

    set_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sets.id", ondelete="CASCADE"), primary_key=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True
    )
    role: Mapped[str] = mapped_column(String(16))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class LetterboxdUser(Base):
    """Cached profile snapshot of a Letterboxd member, keyed by Letterboxd id and shared across
    sets (docs/spec/caching.md). Not owned by any set."""

    __tablename__ = "letterboxd_users"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the Letterboxd id (LID)
    username: Mapped[str] = mapped_column(String(64))
    display_name: Mapped[str] = mapped_column(String(200))
    avatar_url: Mapped[str | None] = mapped_column(String(500))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SetLetterboxdUser(Base):
    """A Letterboxd user observed by a set (docs/spec/letterboxd-users.md)."""

    __tablename__ = "set_letterboxd_users"

    set_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sets.id", ondelete="CASCADE"), primary_key=True
    )
    letterboxd_id: Mapped[str] = mapped_column(
        ForeignKey("letterboxd_users.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class KinoheldCinema(Base):
    """Cached venue snapshot of a Kinoheld cinema, keyed by Kinoheld id and shared across
    sets (docs/spec/caching.md). Not owned by any set."""

    __tablename__ = "kinoheld_cinemas"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the Kinoheld id
    name: Mapped[str] = mapped_column(String(200))
    street: Mapped[str] = mapped_column(String(200))
    postcode: Mapped[str] = mapped_column(String(20))
    city: Mapped[str] = mapped_column(String(100))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    image_url: Mapped[str | None] = mapped_column(String(500))
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LetterboxdList(Base):
    """Cached snapshot of a Letterboxd list, keyed by Letterboxd id and shared across
    sets (docs/spec/caching.md). Not owned by any set."""

    __tablename__ = "letterboxd_lists"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the Letterboxd id
    name: Mapped[str] = mapped_column(String(300))
    owner_username: Mapped[str] = mapped_column(String(64))
    owner_display_name: Mapped[str] = mapped_column(String(200))
    film_count: Mapped[int] = mapped_column(Integer)
    # Changes whenever the list changes; None if the API gave none (see letterboxd-api.md).
    version: Mapped[str | None] = mapped_column(String(32), default=None)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LetterboxdFilm(Base):
    """Cached film details, keyed by Letterboxd id and shared across sets."""

    __tablename__ = "letterboxd_films"

    id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the Letterboxd id
    name: Mapped[str] = mapped_column(String(300))
    release_year: Mapped[int | None] = mapped_column(Integer)
    poster_url: Mapped[str | None] = mapped_column(String(500))
    # Names; None: not stored yet (the row predates them), the film is fetched again when needed.
    directors: Mapped[list[str] | None] = mapped_column(ARRAY(String(200)), default=None)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LetterboxdRanking(Base):
    """Cached ordered film ids of a source (a list, or a dynamic list's order and limit),
    shared across sets (docs/spec/caching.md).
    `key`: `list:<id>` or `films:<sort>:<limit>`."""

    __tablename__ = "letterboxd_rankings"

    key: Mapped[str] = mapped_column(String(100), primary_key=True)
    film_ids: Mapped[list[str]] = mapped_column(ARRAY(String(32)))
    version: Mapped[str | None] = mapped_column(String(32), default=None)  # lists only
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LetterboxdUnwatched(Base):
    """Short-lived cache of a user's next unwatched film in a source (the shared fetching
    window of docs/spec/caching.md). `source`: `list:<id>` or `films:<sort>`."""

    __tablename__ = "letterboxd_unwatched"

    source: Mapped[str] = mapped_column(String(100), primary_key=True)
    letterboxd_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    film_id: Mapped[str | None] = mapped_column(String(32), default=None)  # None: has seen all
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LetterboxdFilmStats(Base):
    """Cached film statistics, keyed by Letterboxd id and shared across sets."""

    __tablename__ = "letterboxd_film_stats"

    film_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    rating: Mapped[float | None] = mapped_column(Float)  # average
    watches: Mapped[int] = mapped_column(Integer)
    likes: Mapped[int] = mapped_column(Integer)
    reviews: Mapped[int] = mapped_column(Integer)
    histogram: Mapped[list[int]] = mapped_column(ARRAY(Integer))  # per half star, ascending
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LetterboxdActivity(Base):
    """A cached item of a member's own activity (docs/spec/caching.md), shared across
    sets. `type` is our activity type id (services.actions.ACTIVITY_TYPES); `data` is
    `services.activity_cache.ActivityData`."""

    __tablename__ = "letterboxd_activity"

    member_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    when_created: Mapped[datetime] = mapped_column(DateTime(timezone=True), primary_key=True)
    type: Mapped[str] = mapped_column(String(16), primary_key=True)
    film_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    data: Mapped[dict] = mapped_column(JSONB)


class LetterboxdActivitySync(Base):
    """When a member's activity was last fetched and the newest item seen then."""

    __tablename__ = "letterboxd_activity_sync"

    member_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    newest_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LetterboxdWatchlist(Base):
    """A film on a member's cached watchlist (docs/spec/caching.md). Only members with a
    `letterboxd_watchlist_sync` row have a (complete) watchlist here."""

    __tablename__ = "letterboxd_watchlist"

    member_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    film_id: Mapped[str] = mapped_column(String(32), primary_key=True)


class LetterboxdWatchlistSync(Base):
    """When a member's watchlist was last read in full."""

    __tablename__ = "letterboxd_watchlist_sync"

    member_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class LetterboxdWatched(Base):
    """A film on a member's cached list of watched films, with the member's rating (docs/spec/
    caching.md). Only members with a `letterboxd_watched_sync` row have a (complete) list here."""

    __tablename__ = "letterboxd_watched"

    member_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    film_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    rating: Mapped[float | None] = mapped_column(Float, default=None)


class LetterboxdWatchedSync(Base):
    """When a member's watched films were last read in full."""

    __tablename__ = "letterboxd_watched_sync"

    member_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class KinoheldProgram(Base):
    """Cached program of a cinema, shared across sets (docs/spec/caching.md). `data` is
    `kinoheld.Program` as JSON."""

    __tablename__ = "kinoheld_programs"

    cinema_id: Mapped[str] = mapped_column(
        ForeignKey("kinoheld_cinemas.id", ondelete="CASCADE"), primary_key=True
    )
    data: Mapped[dict] = mapped_column(JSONB)
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class KinoheldFilmMatch(Base):
    """The Letterboxd film a Kinoheld film was matched to (docs/spec/kinoheld-api.md), or None
    if none was found. Shared across sets."""

    __tablename__ = "kinoheld_film_matches"

    movie_id: Mapped[str] = mapped_column(String(32), primary_key=True)  # the Kinoheld film id
    title: Mapped[str] = mapped_column(String(300))  # for people browsing the cache
    film_id: Mapped[str | None] = mapped_column(String(32), default=None, index=True)
    score: Mapped[float | None] = mapped_column(Float, default=None)  # of the match
    fetched_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class CinemaFilmState(Base):
    """What a set last announced about a film for a Letterboxd user: the cinemas it was shown
    in then (docs/spec/actions.md#cinema-program-execution). Absent: not shown anywhere."""

    __tablename__ = "cinema_film_state"

    set_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("sets.id", ondelete="CASCADE"), primary_key=True
    )
    letterboxd_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    film_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    # `watchlist` (announced for) or `watched` (seen in); see docs/spec/actions.md.
    source: Mapped[str] = mapped_column(String(16), primary_key=True, default="watchlist")
    cinema_ids: Mapped[list[str]] = mapped_column(ARRAY(String(32)))
    # Cinemas of `cinema_ids` that no longer show the film, since when (ISO time): they are kept
    # for the removal grace period, so a short gap in the program is not a departure.
    gone_since: Mapped[dict[str, str]] = mapped_column(
        JSONB, default=dict, server_default=text("'{}'::jsonb")
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ActionUserState(Base):
    """What a track action last announced for a Letterboxd user (docs/spec/actions.md)."""

    __tablename__ = "action_user_state"

    action_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("actions.id", ondelete="CASCADE"), primary_key=True
    )
    letterboxd_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    film_id: Mapped[str | None] = mapped_column(String(32), default=None)  # None: done
    rank: Mapped[int | None] = mapped_column(Integer, default=None)
    # `activity` actions: creation time of the newest activity handled (None: none seen yet).
    latest_activity_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), default=None
    )
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Message(Base):
    """A message produced by an action (docs/spec/channels.md#messages); also the app feed."""

    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_feed", "set_id", "created_at", "id"),
        Index("ix_messages_created", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    set_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sets.id", ondelete="CASCADE"))
    action_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("actions.id", ondelete="SET NULL"), default=None
    )
    type: Mapped[str] = mapped_column(String(50))
    version: Mapped[int] = mapped_column(Integer)
    payload: Mapped[dict] = mapped_column(JSONB)
    # Produced by a test run of an action (docs/spec/actions.md#test-run), not by real activity.
    test: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class SetChannel(Base):
    """An external channel of a set (docs/spec/channels.md). The app feed is implicit."""

    __tablename__ = "channels"
    __table_args__ = (
        CheckConstraint("type IN ('telegram')", name="ck_channel_type"),
        UniqueConstraint("set_id", "type", "destination", name="uq_channel_destination"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    set_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sets.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(16))
    # Telegram: the chat id.
    destination: Mapped[str] = mapped_column(String(64))
    # Telegram: `private`, `group` or `supergroup`; and the group's title or the person's name.
    chat_type: Mapped[str | None] = mapped_column(String(16), default=None)
    title: Mapped[str] = mapped_column(String(200))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    # The last attempt to send something (a message or a test message) and how it went.
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    last_ok: Mapped[bool | None] = mapped_column(Boolean, default=None)
    last_error: Mapped[str | None] = mapped_column(String(300), default=None)
    enabled: Mapped[bool] = mapped_column(Boolean, default=True, server_default="true")
    # True if restricted to the users in `channel_letterboxd_users` (possibly none), like actions.
    users_restricted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # The language of the messages (`en` or `de`), for channel types that have one (Telegram).
    language: Mapped[str] = mapped_column(String(8), default="en", server_default="en")


class ChannelLetterboxdUser(Base):
    """A Letterboxd user a channel is restricted to; only meaningful while the channel has
    `users_restricted` (docs/spec/channels.md#routing)."""

    __tablename__ = "channel_letterboxd_users"

    channel_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("channels.id", ondelete="CASCADE"), primary_key=True
    )
    letterboxd_id: Mapped[str] = mapped_column(
        ForeignKey("letterboxd_users.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class TelegramPairing(Base):
    """A single-use code with which a Telegram chat is connected to a set
    (docs/spec/channels.md#pairing-adding-a-channel). Only the SHA-256 of the code is stored."""

    __tablename__ = "telegram_pairings"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    set_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sets.id", ondelete="CASCADE"), index=True)
    code_hash: Mapped[str] = mapped_column(String(64), unique=True)
    chat: Mapped[str] = mapped_column(String(8))  # what the manager chose: `private` or `group`
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    # Set when completed.
    channel_id: Mapped[uuid.UUID | None] = mapped_column(
        ForeignKey("channels.id", ondelete="SET NULL"), default=None
    )
    # The last reason the chat could not be connected (e.g. the bot may not write there).
    error: Mapped[str | None] = mapped_column(String(300), default=None)


class Action(Base):
    """An instance of a predefined action type in a set (docs/spec/actions.md).

    The type-specific settings are nullable columns; the service sets exactly the ones that
    belong to the type (see `services.actions`).
    """

    __tablename__ = "actions"
    __table_args__ = (
        CheckConstraint(
            "type IN ('cinema_program', 'activity', 'track_list', 'track_dynamic_list')",
            name="ck_action_type",
        ),
        CheckConstraint(
            "compare_with IS NULL OR compare_with <@ ARRAY['watchlist','watched']::varchar[]",
            name="ck_action_compare_with",
        ),
        CheckConstraint(
            "activity_types IS NULL OR activity_types"
            " <@ ARRAY['diary','review','watchlist','like','rating']::varchar[]",
            name="ck_action_activity_types",
        ),
        CheckConstraint(
            "sort IS NULL OR sort IN ('film_name','release_latest','release_earliest',"
            "'rating_high','rating_low','duration_longest','duration_shortest','popularity',"
            "'popularity_week','popularity_month','popularity_year')",
            name="ck_action_sort",
        ),
        CheckConstraint(
            "(type <> 'cinema_program' OR cinema_id IS NOT NULL)"
            " AND (type <> 'track_list' OR list_id IS NOT NULL)",
            name="ck_action_identifying",
        ),
        CheckConstraint(
            "min_rating IS NULL OR (min_rating BETWEEN 0.5 AND 5"
            " AND (min_rating * 2) = floor(min_rating * 2))",
            name="ck_action_min_rating",
        ),
        CheckConstraint(
            "list_limit IS NULL OR list_limit BETWEEN 1 AND 1000", name="ck_action_list_limit"
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    set_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("sets.id", ondelete="CASCADE"), index=True)
    type: Mapped[str] = mapped_column(String(32))
    enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    # `cinema_program`: the cinema (identifying, required, never changed).
    cinema_id: Mapped[str | None] = mapped_column(
        ForeignKey("kinoheld_cinemas.id", ondelete="RESTRICT"), index=True, default=None
    )
    # `cinema_program`: what the program is compared with, see services.actions.COMPARE_WITH.
    compare_with: Mapped[list[str] | None] = mapped_column(ARRAY(String(16)), default=None)
    # `cinema_program`: stars a watched film needs to count (0.5-5, half steps); None: any.
    min_rating: Mapped[float | None] = mapped_column(Float, default=None)
    # `activity`: which activity is announced, see services.actions.ACTIVITY_TYPES.
    activity_types: Mapped[list[str] | None] = mapped_column(ARRAY(String(16)), default=None)
    # `track_list`: the list (identifying, required, never changed).
    list_id: Mapped[str | None] = mapped_column(
        ForeignKey("letterboxd_lists.id", ondelete="RESTRICT"), index=True, default=None
    )
    # `track_list` and `track_dynamic_list`.
    track_next_unwatched: Mapped[bool | None] = mapped_column(Boolean, default=None)
    show_rank: Mapped[bool | None] = mapped_column(Boolean, default=None)
    # All types: true if restricted to the users in `action_letterboxd_users` (possibly none).
    users_restricted: Mapped[bool] = mapped_column(Boolean, default=False, server_default="false")
    # `track_dynamic_list`: order and limit, see services.actions.SORTS.
    sort: Mapped[str | None] = mapped_column(String(24), default=None)
    list_limit: Mapped[int | None] = mapped_column(Integer, default=None)
    # The outcome of the latest run (docs/spec/actions.md#status); null until the first run.
    last_attempt_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    last_ok: Mapped[bool | None] = mapped_column(Boolean, default=None)
    last_error: Mapped[str | None] = mapped_column(String(300), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class ActionLetterboxdUser(Base):
    """A Letterboxd user an action is restricted to; only meaningful while the action has
    `users_restricted` (docs/spec/actions.md)."""

    __tablename__ = "action_letterboxd_users"

    action_id: Mapped[uuid.UUID] = mapped_column(
        ForeignKey("actions.id", ondelete="CASCADE"), primary_key=True
    )
    letterboxd_id: Mapped[str] = mapped_column(
        ForeignKey("letterboxd_users.id", ondelete="RESTRICT"), primary_key=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class Task(Base):
    """A unit of background work: queue entry and, once finished, history (docs/spec/worker.md)."""

    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint(
            "status IN ('pending', 'running', 'done', 'failed')", name="ck_task_status"
        ),
        # Due tasks are claimed oldest first.
        Index("ix_tasks_pending", "run_at", postgresql_where="status = 'pending'"),
        # At most one open task per dedupe key.
        Index(
            "uq_tasks_open_dedupe",
            "dedupe_key",
            unique=True,
            postgresql_where="status IN ('pending', 'running')",
        ),
        Index("ix_tasks_dedupe_created", "dedupe_key", "created_at"),
        Index("ix_tasks_created", "created_at"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    queue: Mapped[str] = mapped_column(String(50), default="default")
    type: Mapped[str] = mapped_column(String(100))
    payload: Mapped[dict] = mapped_column(JSONB, default=dict)
    status: Mapped[str] = mapped_column(String(10), default="pending")
    run_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    attempts: Mapped[int] = mapped_column(Integer, default=0)
    max_attempts: Mapped[int] = mapped_column(Integer, default=3)
    dedupe_key: Mapped[str | None] = mapped_column(String(200), default=None)
    throttle_key: Mapped[str | None] = mapped_column(String(200), default=None)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), default=None)
    error: Mapped[str | None] = mapped_column(Text, default=None)


class WorkerHeartbeat(Base):
    """The single row the worker keeps fresh while it runs (docs/spec/worker.md#heartbeat)."""

    __tablename__ = "worker_heartbeat"
    __table_args__ = (CheckConstraint("id = 1", name="ck_worker_heartbeat_single"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    last_seen: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    current_task: Mapped[str | None] = mapped_column(String(100), default=None)
