"""Actions of a workspace and the Kinoheld cinema selector, see docs/spec/actions.md and
caching.md. Callers own the transaction.
"""

import re
import unicodedata
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import delete, select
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
from ..models import Action, ActionCinema, KinoheldCinema, Workspace

CINEMA_TTL = timedelta(days=30)
MIN_QUERY_LENGTH = 2
MAX_RADIUS_KM = 100
MAX_CINEMAS = 100  # per action
PLACE_CANDIDATES = 30  # fetched from Kinoheld, which returns them in no useful order
PLACE_RESULTS = 8  # returned after ranking

CINEMA_PROGRAM = "cinema_program"
ACTION_TYPES = (CINEMA_PROGRAM,)
# What a cinema program can be compared with. At least one must be selected.
COMPARE_WITH = ("watchlist",)

_CINEMA_ID = re.compile(r"[A-Za-z0-9_-]{1,32}")


class ActionError(Exception):
    """Base class; the message is safe to show to users."""


class NotFound(ActionError):
    pass


class InvalidInput(ActionError):
    pass


def _now() -> datetime:
    return datetime.now(UTC)


def normalize_name(name: str) -> str:
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise InvalidInput("Name must be 1-80 characters.")
    return name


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


async def cinemas_of(
    db: AsyncSession, action_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[KinoheldCinema]]:
    result: dict[uuid.UUID, list[KinoheldCinema]] = {a: [] for a in action_ids}
    rows = await db.execute(
        select(ActionCinema.action_id, KinoheldCinema)
        .join(KinoheldCinema, KinoheldCinema.id == ActionCinema.cinema_id)
        .where(ActionCinema.action_id.in_(action_ids))
        .order_by(KinoheldCinema.name, KinoheldCinema.id)
    )
    for action_id, cinema in rows:
        result[action_id].append(cinema)
    return result


async def list_actions(
    db: AsyncSession, workspace: Workspace
) -> list[tuple[Action, list[KinoheldCinema]]]:
    actions = list(
        await db.scalars(
            select(Action)
            .where(Action.workspace_id == workspace.id)
            .order_by(Action.created_at, Action.id)
        )
    )
    cinemas = await cinemas_of(db, [a.id for a in actions])
    return [(a, cinemas[a.id]) for a in actions]


async def get_action(db: AsyncSession, workspace: Workspace, action_id: uuid.UUID) -> Action:
    action = await db.scalar(
        select(Action).where(Action.id == action_id, Action.workspace_id == workspace.id)
    )
    if action is None:
        raise NotFound("No such action.")
    return action


async def create_action(db: AsyncSession, workspace: Workspace, type_: str, name: str) -> Action:
    if type_ not in ACTION_TYPES:
        raise InvalidInput("Unknown action type.")
    action = Action(workspace_id=workspace.id, type=type_, name=normalize_name(name), enabled=True)
    db.add(action)
    await db.flush()
    return action


async def update_action(
    db: AsyncSession,
    client: KinoheldClient | None,
    action: Action,
    *,
    name: str | None = None,
    enabled: bool | None = None,
    cinema_ids: list[str] | None = None,
    compare_with: list[str] | None = None,
) -> None:
    """Change the given fields; `cinema_ids` replaces the whole cinema list."""
    if name is not None:
        action.name = normalize_name(name)
    if enabled is not None:
        action.enabled = enabled
    if compare_with is not None:
        chosen = list(dict.fromkeys(compare_with))
        if not chosen or not all(c in COMPARE_WITH for c in chosen):
            raise InvalidInput("Choose at least one valid thing to compare with.")
        action.compare_with = [c for c in COMPARE_WITH if c in chosen]  # canonical order
    if cinema_ids is not None:
        ids = list(dict.fromkeys(cinema_ids))  # de-duplicated, order kept
        if len(ids) > MAX_CINEMAS:
            raise InvalidInput(f"At most {MAX_CINEMAS} cinemas per action.")
        if not all(_CINEMA_ID.fullmatch(i) for i in ids):
            raise InvalidInput("Invalid cinema id.")
        current = set(
            await db.scalars(
                select(ActionCinema.cinema_id).where(ActionCinema.action_id == action.id)
            )
        )
        added = [i for i in ids if i not in current]
        if added:
            assert client is not None
            # Adding is a deliberate act, so take current venue data (caching.md: hot data).
            await ensure_cinemas(db, client, added, fresh=True)
        await db.execute(
            delete(ActionCinema).where(
                ActionCinema.action_id == action.id, ActionCinema.cinema_id.not_in(ids)
            )
        )
        for i in added:
            db.add(ActionCinema(action_id=action.id, cinema_id=i))
    await db.flush()


async def delete_action(db: AsyncSession, action: Action) -> None:
    await db.delete(action)
    await db.flush()
