"""Save what the LeadIntelligenceAgent learns as a note on the record."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents import LEAD_INTELLIGENCE
from app.ai.agents.lead_intelligence import format_research_note, research_account_record, research_contact_record
from app.models import Account, Contact, Note
from app.schemas.ai import ResearchInsights
from app.services.audit import log_audit
from app.services.lookups import require_in_team


async def research_contact(
    db: AsyncSession, contact_id: UUID, *, team_id: UUID, actor_id: str | None = None
) -> ResearchInsights:
    """Research a contact and store the result. Raises LLMError when AI is unavailable."""
    contact = await require_in_team(db, Contact, contact_id, team_id=team_id)
    account = await db.get(Account, contact.account_id) if contact.account_id else None
    await db.commit()  # Release the connection while waiting for the model.
    insights = await research_contact_record(contact, account, team_id=team_id)
    await _save(db, insights, entity_type="contact", entity_id=contact.id, team_id=team_id, actor_id=actor_id)
    return insights


async def research_account(
    db: AsyncSession, account_id: UUID, *, team_id: UUID, actor_id: str | None = None
) -> ResearchInsights:
    """Research an account and store the result. Raises LLMError when AI is unavailable."""
    account = await require_in_team(db, Account, account_id, team_id=team_id)
    await db.commit()  # Release the connection while waiting for the model.
    insights = await research_account_record(account, team_id=team_id)
    await _save(db, insights, entity_type="account", entity_id=account.id, team_id=team_id, actor_id=actor_id)
    return insights


async def get_outreach_angle(db: AsyncSession, *, team_id: UUID, contact_id: UUID) -> str | None:
    """Return the suggested angle from an earlier research note."""
    note = await _find_note(db, entity_type="contact", entity_id=contact_id, team_id=team_id)
    if note is None:
        return None
    prefix = "Outreach angle: "
    return next((line.removeprefix(prefix) for line in note.body.splitlines() if line.startswith(prefix)), None)


async def _find_note(db: AsyncSession, *, entity_type: str, entity_id: UUID, team_id: UUID) -> Note | None:
    return await db.scalar(
        select(Note)
        .where(
            Note.team_id == team_id,
            Note.entity_type == entity_type,
            Note.entity_id == entity_id,
            Note.created_by_user_id == LEAD_INTELLIGENCE,
        )
        .limit(1)
    )


async def _save(
    db: AsyncSession,
    insights: ResearchInsights,
    *,
    entity_type: str,
    entity_id: UUID,
    team_id: UUID,
    actor_id: str | None,
) -> None:
    """Keep one research note per record, so repeated research updates it."""
    note = await _find_note(db, entity_type=entity_type, entity_id=entity_id, team_id=team_id)
    if note is None:
        note = Note(
            team_id=team_id, entity_type=entity_type, entity_id=entity_id, created_by_user_id=LEAD_INTELLIGENCE, body=""
        )
        db.add(note)
    note.body = format_research_note(insights)
    await log_audit(
        db,
        action="agent.research_completed",
        entity_type=entity_type,
        entity_id=str(entity_id),
        actor_type="ai",
        actor_id=actor_id,
        team_id=team_id,
        metadata={"confidence": insights.confidence_score},
    )
    await db.commit()
