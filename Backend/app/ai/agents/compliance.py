"""ComplianceAgent: checks every outbound message against the rule packs.

It is deterministic on purpose. A language model must not decide what is legal to send.
"""

from __future__ import annotations

from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.compliance import ComplianceResult, OutboundMessage, check_outbound
from app.ai.compliance.rules import Channel, Stage
from app.models import ComplianceCheck, Contact, Team


def check_message(
    *,
    contact: Contact,
    team: Team,
    subject: str,
    body: str,
    channel: Channel = "email",
    stage: Stage = "draft",
) -> ComplianceResult:
    """Check a message to a contact without recording the result."""
    is_sms = channel == "sms"
    return check_outbound(
        OutboundMessage(
            channel=channel,
            stage=stage,
            recipient=contact.phone if is_sms else contact.email,
            subject=subject,
            body=body,
            has_consent=contact.consent_sms if is_sms else contact.consent_email,
            sender_postal_address=team.postal_address,
        )
    )


def record_check(
    db: AsyncSession,
    result: ComplianceResult,
    *,
    team_id: UUID,
    contact_id: UUID,
    channel: Channel,
    stage: Stage,
    approval_id: UUID | None = None,
) -> None:
    """Keep the decision as evidence. The caller commits."""
    db.add(
        ComplianceCheck(
            team_id=team_id,
            contact_id=contact_id,
            approval_id=approval_id,
            channel=channel,
            stage=stage,
            passed=result.passed,
            findings=result.to_json(),
        )
    )
