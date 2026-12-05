"""The outcome of an action's runs (docs/spec/actions.md#status). Callers own the transaction."""

from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ..messaging.types import ActionFailed
from ..models import Action, KinoheldCinema, LetterboxdList
from . import messages
from .actions import TRACK_DYNAMIC_LIST


async def record_run(db: AsyncSession, action: Action, error: str | None) -> None:
    """Remember how the latest run of an action went (None: it worked). A run that fails after
    one that did not publishes an `action_failed` message; it is not repeated while the action
    keeps failing."""
    announce = error is not None and action.last_ok is not False
    action.last_attempt_at = datetime.now(UTC)
    action.last_ok = error is None
    action.last_error = error[:300] if error else None
    if announce:
        name = None
        if action.cinema_id:
            cinema = await db.get(KinoheldCinema, action.cinema_id)
            name = cinema.name if cinema else None
        elif action.list_id:
            lst = await db.get(LetterboxdList, action.list_id)
            name = lst.name if lst else None
        dynamic = action.type == TRACK_DYNAMIC_LIST
        await messages.publish(
            db,
            action.workspace_id,
            action.id,
            ActionFailed(
                action_type=action.type,
                name=name,
                sort=action.sort if dynamic else None,
                limit=action.list_limit if dynamic else None,
                error=action.last_error or "",
            ),
        )
