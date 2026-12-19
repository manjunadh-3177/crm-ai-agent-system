"""Check that records referenced by a request belong to the caller's team."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Account, Contact, Deal, DealStage, Product, User

_LABELS: dict[type[Any], str] = {
    Account: "Account",
    Contact: "Contact",
    Deal: "Deal",
    DealStage: "Stage",
    Product: "Product",
    User: "User",
}


async def require_in_team(db: AsyncSession, model: type[Any], record_id: UUID, *, team_id: UUID) -> Any:
    """Return the record, or raise 404. Other teams' records look exactly like missing ones."""
    record = await db.get(model, record_id)
    if record is None or record.team_id != team_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=f"{_LABELS[model]} not found.")
    return record


async def require_links_in_team(
    db: AsyncSession,
    *,
    team_id: UUID,
    contact_id: UUID | None = None,
    deal_id: UUID | None = None,
    account_id: UUID | None = None,
    user_id: UUID | None = None,
) -> None:
    """Validate the optional links of a task, meeting, deal or contact."""
    for model, record_id in ((Contact, contact_id), (Deal, deal_id), (Account, account_id), (User, user_id)):
        if record_id is not None:
            await require_in_team(db, model, record_id, team_id=team_id)
