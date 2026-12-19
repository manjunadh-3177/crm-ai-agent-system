"""Consent changes, with an append-only history."""

from __future__ import annotations

from typing import Literal

from sqlalchemy.ext.asyncio import AsyncSession

from app.models import ConsentRecord, Contact
from app.services.audit import log_audit

ConsentSource = Literal["user", "import", "unsubscribe_link", "sms_keyword"]


async def record_consent(
    db: AsyncSession,
    contact: Contact,
    *,
    channel: Literal["email", "sms"],
    granted: bool,
    source: ConsentSource,
    actor_id: str | None = None,
) -> None:
    """Set consent on the contact and record who changed it and how. The caller commits."""
    setattr(contact, f"consent_{channel}", granted)
    db.add(
        ConsentRecord(
            team_id=contact.team_id,
            contact_id=contact.id,
            channel=channel,
            granted=granted,
            source=source,
            actor_id=actor_id,
        )
    )
    await log_audit(
        db,
        action="consent.granted" if granted else "consent.withdrawn",
        entity_type="contact",
        entity_id=str(contact.id),
        actor_type="user" if source in {"user", "import"} else "contact",
        actor_id=actor_id,
        team_id=contact.team_id,
        metadata={"channel": channel, "source": source},
    )
