"""History of outbound email."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import EmailMessage


async def list_emails(
    db: AsyncSession,
    *,
    team_id: UUID,
    contact_id: UUID | None = None,
    deal_id: UUID | None = None,
    limit: int = 100,
    offset: int = 0,
) -> list[EmailMessage]:
    """Return emails, newest first."""
    query = select(EmailMessage).where(EmailMessage.team_id == team_id)
    if contact_id is not None:
        query = query.where(EmailMessage.contact_id == contact_id)
    if deal_id is not None:
        query = query.where(EmailMessage.deal_id == deal_id)
    result = await db.execute(query.order_by(EmailMessage.created_at.desc()).limit(limit).offset(offset))
    return list(result.scalars())
