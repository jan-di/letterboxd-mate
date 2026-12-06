"""The outcome of an action's runs (docs/spec/actions.md#status). Callers own the transaction."""

import logging
from datetime import UTC, datetime

from sqlalchemy.ext.asyncio import AsyncSession

from ..models import Action

log = logging.getLogger(__name__)


async def record_run(db: AsyncSession, action: Action, error: str | None) -> None:
    """Remember how the latest run of an action went (None: it worked). A failure is shown in
    the action's status and logged; it is not sent to the channels."""
    action.last_attempt_at = datetime.now(UTC)
    action.last_ok = error is None
    action.last_error = error[:300] if error else None
    if error is not None:
        log.warning("Action %s (%s) failed: %s", action.id, action.type, error)
