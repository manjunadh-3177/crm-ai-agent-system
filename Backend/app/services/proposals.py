"""Proposal documents."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.proposal import write_proposal
from app.models import Deal, Document
from app.services.audit import log_audit
from app.services.deals import get_deal_or_404
from app.services.lookups import require_in_team


async def generate_proposal(
    db: AsyncSession, *, deal_id: UUID, team_id: UUID, actor_id: str | None = None
) -> Document:
    """Write a proposal for a deal and store it as a draft document."""
    deal = await get_deal_or_404(db, deal_id, team_id=team_id)
    await db.commit()  # Release the connection while waiting for the model.
    title, content = await write_proposal(deal)
    document = Document(
        team_id=team_id,
        deal_id=deal.id,
        contact_id=deal.contact_id,
        account_id=deal.account_id,
        title=title,
        content=content,
        document_type="proposal",
        content_format="markdown",
        status="draft",
    )
    db.add(document)
    await db.flush()
    await log_audit(
        db,
        action="proposal.generated",
        entity_type="document",
        entity_id=str(document.id),
        actor_type="ai",
        actor_id=actor_id,
        team_id=team_id,
        metadata={"deal_id": str(deal.id), "title": title},
    )
    await db.commit()
    return document


async def list_proposals(db: AsyncSession, *, deal_id: UUID, team_id: UUID) -> list[Document]:
    """Return a deal's proposals, newest first."""
    await require_in_team(db, Deal, deal_id, team_id=team_id)
    result = await db.execute(
        select(Document)
        .where(Document.team_id == team_id, Document.deal_id == deal_id, Document.document_type == "proposal")
        .order_by(Document.created_at.desc())
    )
    return list(result.scalars())
