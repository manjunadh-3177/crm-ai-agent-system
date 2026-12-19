"""Track when something last happened on a deal."""

from __future__ import annotations

from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Deal, DealStage


async def record_deal_activity(
    db: AsyncSession,
    *,
    team_id: UUID,
    deal_id: UUID | None = None,
    contact_id: UUID | None = None,
) -> None:
    """Mark open deals as active after a person or the customer did something.

    Pass a deal, or a contact to cover every open deal with them. The caller commits.
    """
    targets = [
        condition
        for condition in (
            Deal.id == deal_id if deal_id else None,
            Deal.contact_id == contact_id if contact_id else None,
        )
        if condition is not None
    ]
    if not targets:
        return
    open_stages = select(DealStage.id).where(DealStage.team_id == team_id, DealStage.is_closed.is_(False))
    await db.execute(
        update(Deal)
        .where(Deal.team_id == team_id, Deal.stage_id.in_(open_stages), or_(*targets))
        .values(last_activity_at=datetime.now(UTC), deal_health="healthy", deal_reason="Recent activity.")
        .execution_options(synchronize_session=False)
    )
