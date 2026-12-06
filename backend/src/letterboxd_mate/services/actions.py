"""Actions of a set and the Kinoheld cinema selector, see docs/spec/actions.md and
caching.md. Callers own the transaction.
"""

import re
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, exists, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from ..kinoheld import (
    MIN_RADIUS_KM,
    Cinema,
    KinoheldClient,
    KinoheldError,
    Location,
    Place,
)
from ..letterboxd import LetterboxdClient
from ..models import (
    Action,
    ActionLetterboxdUser,
    FilmSet,
    KinoheldCinema,
    LetterboxdList,
    LetterboxdUser,
    SetLetterboxdUser,
    Task,
)
from . import letterboxd_lists, tasks

CINEMA_TTL = timedelta(days=30)
MIN_QUERY_LENGTH = 2
MAX_RADIUS_KM = 100
PLACE_CANDIDATES = 30  # fetched from Kinoheld, which returns them in no useful order
PLACE_RESULTS = 8  # returned after ranking


CINEMA_PROGRAM = "cinema_program"
ACTIVITY = "activity"
TRACK_LIST = "track_list"
TRACK_DYNAMIC_LIST = "track_dynamic_list"
ACTION_TYPES = (CINEMA_PROGRAM, ACTIVITY, TRACK_LIST, TRACK_DYNAMIC_LIST)
# What a cinema program can be compared with. May be none.
COMPARE_WITH = ("watchlist", "watched")
WATCHLIST_OPTION = "watchlist"  # the only one new actions start with
# Which activity an `activity` action announces, in canonical order. May be none.
ACTIVITY_TYPES = ("diary", "review", "watchlist", "like", "rating")
# Orders of a dynamic list: our id -> Letterboxd API `sort` value.
SORTS = {
    "film_name": "FilmName",
    "release_latest": "ReleaseDateLatestFirst",
    "release_earliest": "ReleaseDateEarliestFirst",
    "rating_high": "AverageRatingHighToLow",
    "rating_low": "AverageRatingLowToHigh",
    "duration_longest": "FilmDurationLongestFirst",
    "duration_shortest": "FilmDurationShortestFirst",
    "popularity": "FilmPopularity",
    "popularity_week": "FilmPopularityThisWeek",
    "popularity_month": "FilmPopularityThisMonth",
    "popularity_year": "FilmPopularityThisYear",
}
DEFAULT_SORT = "popularity"
DEFAULT_LIMIT = 100
MAX_LIMIT = 1000

# Settings that can be changed after creation, per type (everything else must stay unset).
# The identifying settings (cinema, list) are chosen at creation and never change.
_FIELDS = {
    CINEMA_PROGRAM: {"compare_with", "min_rating"},
    ACTIVITY: {"activity_types"},
    TRACK_LIST: {"track_next_unwatched", "show_rank"},
    TRACK_DYNAMIC_LIST: {"sort", "limit", "track_next_unwatched", "show_rank"},
}

_CINEMA_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")


class ActionError(Exception):
    """Base class; the message is safe to show to users."""


class NotFound(ActionError):
    pass


class InvalidInput(ActionError):
    pass


class Busy(ActionError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


# --- cinema selector (live search, nothing is cached here) ------------------------------


async def search_cinemas(
    client: KinoheldClient,
    query: str | None,
    *,
    latitude: float | None = None,
    longitude: float | None = None,
    radius_km: int = MIN_RADIUS_KM,
) -> list[Cinema]:
    query = (query or "").strip() or None
    if query is not None and len(query) < MIN_QUERY_LENGTH:
        raise InvalidInput(f"Enter at least {MIN_QUERY_LENGTH} characters.")
    if (latitude is None) != (longitude is None):
        raise InvalidInput("Give both latitude and longitude.")
    location = None
    if latitude is not None and longitude is not None:
        if not (-90 <= latitude <= 90 and -180 <= longitude <= 180):
            raise InvalidInput("That is not a valid location.")
        if not MIN_RADIUS_KM <= radius_km <= MAX_RADIUS_KM:
            raise InvalidInput(f"The radius must be {MIN_RADIUS_KM}-{MAX_RADIUS_KM} km.")
        location = Location(latitude=latitude, longitude=longitude)
    if query is None and location is None:
        raise InvalidInput("Search by name or pick a location.")
    return await client.search_cinemas(
        query[:100] if query else None, location=location, radius_km=radius_km
    )


def _fold(text: str) -> str:
    """Case- and accent-insensitive form for comparing names."""
    decomposed = unicodedata.normalize("NFKD", text.casefold())
    return "".join(c for c in decomposed if not unicodedata.combining(c))


def place_relevance(query: str, name: str) -> tuple[int, float]:
    """Sort key, best first: how well the place name matches what was typed.

    Tiers: exact name, name starts with the text, a word of the name starts with it, name
    contains it, other (e.g. a postcode match). Within a tier the larger share of the name
    that was typed wins ("Koblenz am Rhein" before "Kettig bei Koblenz am Rhein").
    """
    q, n = _fold(query.strip()), _fold(name)
    if n == q:
        tier = 0
    elif n.startswith(q):
        tier = 1
    elif re.search(rf"(?<!\w){re.escape(q)}", n):
        tier = 2
    elif q in n:
        tier = 3
    else:
        tier = 4
    return tier, -len(q) / max(len(n), 1)


async def search_places(client: KinoheldClient, query: str) -> list[Place]:
    """Places matching the text, most relevant first."""
    query = query.strip()
    if len(query) < MIN_QUERY_LENGTH:
        raise InvalidInput(f"Enter at least {MIN_QUERY_LENGTH} characters.")
    query = query[:100]
    found = await client.search_places(query, limit=PLACE_CANDIDATES)
    found.sort(key=lambda p: place_relevance(query, p.name))  # stable: ties keep Kinoheld's order
    return found[:PLACE_RESULTS]


# --- cinema cache ------------------------------------------------------------------------


async def _store(db: AsyncSession, cinemas: list[Cinema]) -> None:
    now = _now()
    for c in cinemas:
        values = {
            "id": c.id,
            "name": c.name,
            "street": c.street,
            "postcode": c.postcode,
            "city": c.city,
            "latitude": c.latitude,
            "longitude": c.longitude,
            "image_url": c.image_url,
            "fetched_at": now,
        }
        stmt = insert(KinoheldCinema).values(**values)
        await db.execute(
            stmt.on_conflict_do_update(
                index_elements=[KinoheldCinema.id],
                set_={k: v for k, v in values.items() if k != "id"},
            )
        )


async def ensure_cinemas(
    db: AsyncSession, client: KinoheldClient, ids: list[str], *, fresh: bool = False
) -> None:
    """Make sure every id is cached and not older than CINEMA_TTL (or `fresh`).

    A failed refetch falls back to the cached copy; ids that were never cached must exist at
    Kinoheld, otherwise NotFound.
    """
    cached = {
        c.id: c for c in await db.scalars(select(KinoheldCinema).where(KinoheldCinema.id.in_(ids)))
    }
    now = _now()
    wanted = [
        i for i in ids if fresh or i not in cached or now - cached[i].fetched_at >= CINEMA_TTL
    ]
    if not wanted:
        return
    try:
        found = await client.get_cinemas(wanted)
    except KinoheldError:
        if all(i in cached for i in wanted):
            return
        raise
    await _store(db, found)
    known = {c.id for c in found} | set(cached)
    if missing := [i for i in ids if i not in known]:
        raise NotFound(f"Unknown cinema: {missing[0]}.")


# --- actions -----------------------------------------------------------------------------


async def cinema_of(db: AsyncSession, action: Action) -> KinoheldCinema | None:
    """The cinema of a `cinema_program` action."""
    return await db.get(KinoheldCinema, action.cinema_id) if action.cinema_id else None


async def list_of(db: AsyncSession, action: Action) -> LetterboxdList | None:
    """The list of a `track_list` action."""
    return await db.get(LetterboxdList, action.list_id) if action.list_id else None


async def users_of(
    db: AsyncSession, actions: list[Action]
) -> dict[uuid.UUID, list[LetterboxdUser]]:
    """The Letterboxd users restricted actions are restricted to (possibly none). Actions that
    use all users are absent."""
    result: dict[uuid.UUID, list[LetterboxdUser]] = {
        a.id: [] for a in actions if a.users_restricted
    }
    action_ids = list(result)
    rows = await db.execute(
        select(ActionLetterboxdUser.action_id, LetterboxdUser)
        .join(LetterboxdUser, LetterboxdUser.id == ActionLetterboxdUser.letterboxd_id)
        .where(ActionLetterboxdUser.action_id.in_(action_ids))
        .order_by(LetterboxdUser.username, LetterboxdUser.id)
    )
    for action_id, user in rows:
        result[action_id].append(user)
    return result


async def set_users(db: AsyncSession, action: Action, ids: list[str] | None) -> None:
    """Restrict the action to these users of its set, or to all of them with None."""
    if ids is None:
        action.users_restricted = False
        await db.execute(
            delete(ActionLetterboxdUser).where(ActionLetterboxdUser.action_id == action.id)
        )
        return
    ids = list(dict.fromkeys(ids))
    if not ids:
        raise InvalidInput("Select at least one Letterboxd user, or use all of them.")
    in_set = set(
        await db.scalars(
            select(SetLetterboxdUser.letterboxd_id).where(
                SetLetterboxdUser.set_id == action.set_id,
                SetLetterboxdUser.letterboxd_id.in_(ids),
            )
        )
    )
    if any(i not in in_set for i in ids):
        raise InvalidInput("That Letterboxd user is not in this set.")
    action.users_restricted = True
    await db.execute(
        delete(ActionLetterboxdUser).where(
            ActionLetterboxdUser.action_id == action.id,
            ActionLetterboxdUser.letterboxd_id.not_in(ids),
        )
    )
    current = set(
        await db.scalars(
            select(ActionLetterboxdUser.letterboxd_id).where(
                ActionLetterboxdUser.action_id == action.id
            )
        )
    )
    for i in ids:
        if i not in current:
            db.add(ActionLetterboxdUser(action_id=action.id, letterboxd_id=i))


class Unset:
    """Marks a setting that was not given, as opposed to None (which means "all users")."""


UNSET = Unset()


async def list_actions(db: AsyncSession, set: FilmSet) -> list[Action]:
    return list(
        await db.scalars(
            select(Action).where(Action.set_id == set.id).order_by(Action.created_at, Action.id)
        )
    )


async def get_action(db: AsyncSession, set: FilmSet, action_id: uuid.UUID) -> Action:
    action = await db.scalar(select(Action).where(Action.id == action_id, Action.set_id == set.id))
    if action is None:
        raise NotFound("No such action.")
    return action


async def create_action(
    db: AsyncSession,
    set: FilmSet,
    type_: str,
    *,
    cinema_id: str | None = None,
    list_id: str | None = None,
    kinoheld: KinoheldClient | None = None,
    letterboxd: LetterboxdClient | None = None,
) -> Action:
    """Add an action. The identifying setting of the type (cinema, list) is required, any other
    type must not get one."""
    if type_ not in ACTION_TYPES:
        raise InvalidInput("Unknown action type.")
    if (cinema_id is not None) != (type_ == CINEMA_PROGRAM) or (list_id is not None) != (
        type_ == TRACK_LIST
    ):
        raise InvalidInput(
            "A cinema program needs a cinema and a track list needs a list; "
            "other actions have neither."
        )
    action = Action(set_id=set.id, type=type_, enabled=True)
    # New actions start with all options (docs/spec/actions.md).
    if type_ == CINEMA_PROGRAM:
        assert cinema_id is not None and kinoheld is not None
        if not _CINEMA_ID.fullmatch(cinema_id):
            raise InvalidInput("Invalid cinema id.")
        # Adding is a deliberate act, so take current venue data (caching.md: hot data).
        await ensure_cinemas(db, kinoheld, [cinema_id], fresh=True)
        action.cinema_id = cinema_id
        action.compare_with = [WATCHLIST_OPTION]  # the other options are opt-in
    elif type_ == ACTIVITY:
        action.activity_types = list(ACTIVITY_TYPES)
    else:
        if type_ == TRACK_LIST:
            assert list_id is not None and letterboxd is not None
            action.list_id = (
                await letterboxd_lists.get_list(db, letterboxd, list_id, fresh=True)
            ).id
        action.track_next_unwatched = True
        action.show_rank = True
        if type_ == TRACK_DYNAMIC_LIST:
            action.sort = DEFAULT_SORT
            action.list_limit = DEFAULT_LIMIT
    db.add(action)
    await db.flush()
    return action


async def update_action(
    db: AsyncSession,
    action: Action,
    *,
    enabled: bool | None = None,
    compare_with: list[str] | None = None,
    activity_types: list[str] | None = None,
    track_next_unwatched: bool | None = None,
    show_rank: bool | None = None,
    sort: str | None = None,
    limit: int | None = None,
    min_rating: float | None | Unset = UNSET,
    letterboxd_user_ids: list[str] | None | Unset = UNSET,
) -> None:
    """Change the given fields; fields that do not belong to the action's type are rejected."""
    given = {
        k
        for k, v in {
            "compare_with": compare_with,
            "activity_types": activity_types,
            "track_next_unwatched": track_next_unwatched,
            "show_rank": show_rank,
            "sort": sort,
            "limit": limit,
            "min_rating": None if isinstance(min_rating, Unset) else 0,  # None clears it
        }.items()
        if v is not None
    }
    if given - _FIELDS[action.type]:
        raise InvalidInput("That setting does not exist for this type of action.")
    if enabled is not None:
        action.enabled = enabled
    if not isinstance(letterboxd_user_ids, Unset):
        await set_users(db, action, letterboxd_user_ids)
    if compare_with is not None:
        chosen = list(dict.fromkeys(compare_with))
        if not all(c in COMPARE_WITH for c in chosen):
            raise InvalidInput("Unknown thing to compare with.")
        action.compare_with = [c for c in COMPARE_WITH if c in chosen]  # canonical order
    if not isinstance(min_rating, Unset):
        if min_rating is not None and not (0.5 <= min_rating <= 5 and min_rating * 2 % 1 == 0):
            raise InvalidInput("The minimum rating is 0.5 to 5 stars in half steps.")
        action.min_rating = min_rating
    if activity_types is not None:
        chosen = list(dict.fromkeys(activity_types))
        if not all(c in ACTIVITY_TYPES for c in chosen):
            raise InvalidInput("Unknown type of activity.")
        action.activity_types = [c for c in ACTIVITY_TYPES if c in chosen]  # canonical order
    if track_next_unwatched is not None:
        action.track_next_unwatched = track_next_unwatched
    if show_rank is not None:
        action.show_rank = show_rank
    if sort is not None:
        if sort not in SORTS:
            raise InvalidInput("Unknown order.")
        action.sort = sort
    if limit is not None:
        if not 1 <= limit <= MAX_LIMIT:
            raise InvalidInput(f"The limit must be 1-{MAX_LIMIT}.")
        action.list_limit = limit
    await db.flush()


async def delete_action(db: AsyncSession, action: Action) -> None:
    await db.delete(action)
    await db.flush()


async def request_test(db: AsyncSession, action: Action) -> None:
    """Queue a test run (docs/spec/actions.md#test-run): the run of the saved configuration with
    `force`. Refused if the action would do nothing, or if a run of it is already open."""
    if not action.enabled:
        raise InvalidInput("The action is disabled.")
    if action.type in (TRACK_LIST, TRACK_DYNAMIC_LIST) and not action.track_next_unwatched:
        raise InvalidInput("Tracking the next unwatched film is off.")
    if action.type == CINEMA_PROGRAM and not action.compare_with:
        raise InvalidInput("The action compares with nothing.")
    if action.type == ACTIVITY and not action.activity_types:
        raise InvalidInput("No activity types are selected.")
    task_type = f"action.{action.type}.run"
    busy = await db.scalar(
        select(
            exists().where(
                Task.type == task_type,
                Task.status.in_(tasks.OPEN),
                Task.payload["action_id"].astext == str(action.id),
            )
        )
    )
    if busy:
        raise Busy("A run of this action is already queued or running.")
    await tasks.enqueue(
        db,
        task_type,
        {"action_id": str(action.id), "force": True},
        max_attempts=1,  # a test is answered once, not retried minutes later
        dedupe_key=f"{task_type}:{action.id}:test",
    )
