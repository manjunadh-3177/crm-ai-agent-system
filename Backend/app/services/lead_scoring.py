"""Apply the LeadIntelligenceAgent's score to a contact."""

from __future__ import annotations

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.lead_intelligence import score_contact
from app.models import Contact
from app.services.audit import log_audit
from app.services.automations import run_trigger
from app.services.notifications import create_notification
from app.services.tasks import ensure_agent_task


async def apply_lead_score(db: AsyncSession, contact: Contact, *, actor_id: str | None = None) -> bool:
    """Score a contact and return whether it became a hot lead for the first time.

    The caller commits, then calls ``announce_hot_lead`` when this returns True.
    """
    score, tier, reason = score_contact(contact)
    if (contact.lead_score, contact.lead_tier, contact.lead_reason) != (score, tier, reason):
        contact.lead_score, contact.lead_tier, contact.lead_reason = score, tier, reason
        await log_audit(
            db,
            action="agent.lead_qualified",
            entity_type="contact",
            entity_id=str(contact.id),
            actor_type="ai",
            actor_id=actor_id,
            team_id=contact.team_id,
            metadata={"score": score, "tier": tier},
        )
    if tier != "Hot":
        return False
    task = await ensure_agent_task(
        db,
        team_id=contact.team_id,
        agent_key=f"hot_lead:{contact.id}",
        repeat_after=None,
        title=f"Contact hot lead: {contact.full_name}",
        description=f"Lead score {score}/100. {reason}.",
        priority="high",
        contact_id=contact.id,
        account_id=contact.account_id,
    )
    if task is None:
        return False
    await create_notification(
        db,
        team_id=contact.team_id,
        type="lead.hot",
        title="New hot lead",
        message=f"{contact.full_name} scored {score}/100.",
        entity_type="contact",
        entity_id=str(contact.id),
    )
    return True


async def announce_hot_lead(contact: Contact) -> None:
    """Run the automations for a new hot lead."""
    await run_trigger(
        contact.team_id,
        "lead.qualified_hot",
        {
            "id": str(contact.id),
            "contact_id": str(contact.id),
            "account_id": str(contact.account_id) if contact.account_id else None,
            "lead_tier": contact.lead_tier,
        },
    )
