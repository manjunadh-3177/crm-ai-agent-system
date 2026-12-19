"""Contact service layer."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.events import emit_event
from app.jobs import dispatch_job
from app.models import Account, Contact, Deal
from app.schemas.crm import BulkDeleteRequest, BulkOperationResponse, ContactCreate, ContactUpdate
from app.services.audit import log_audit
from app.services.automations import run_trigger
from app.services.consent import record_consent
from app.services.lead_scoring import announce_hot_lead, apply_lead_score
from app.services.lookups import require_in_team


async def list_contacts(db: AsyncSession, *, team_id: UUID) -> list[Contact]:
    """Return all contacts."""
    result = await db.execute(select(Contact).where(Contact.team_id == team_id).order_by(Contact.created_at))
    return list(result.scalars())


async def create_contact(
    db: AsyncSession,
    payload: ContactCreate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Contact:
    """Create a contact, then start automations and the lead workflow."""
    if payload.account_id is not None:
        await require_in_team(db, Account, payload.account_id, team_id=team_id)
    await _require_unused_email(db, payload.email, team_id=team_id)

    contact = Contact(team_id=team_id, **payload.model_dump())
    db.add(contact)
    await db.flush()
    await _audit(db, contact, "contact.created", actor_id=actor_id)
    for channel in ("email", "sms"):
        if getattr(contact, f"consent_{channel}"):
            await record_consent(db, contact, channel=channel, granted=True, source="user", actor_id=actor_id)
    is_new_hot_lead = await apply_lead_score(db, contact, actor_id=actor_id)
    await db.commit()

    await emit_event("contact.created", {"contact_id": str(contact.id), "team_id": str(team_id)})
    await run_trigger(
        team_id,
        "contact.created",
        {
            "id": str(contact.id),
            "contact_id": str(contact.id),
            "account_id": str(contact.account_id) if contact.account_id else None,
            "lead_tier": contact.lead_tier,
        },
    )
    if is_new_hot_lead:
        await announce_hot_lead(contact)
    await dispatch_job(
        "workflow_job",
        team_id=str(team_id),
        workflow="lead_intake",
        trigger="contact.created",
        entity_id=str(contact.id),
        actor_id=actor_id,
    )
    return contact


async def update_contact(
    db: AsyncSession,
    contact_id: UUID,
    payload: ContactUpdate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Contact:
    """Change a contact and its score."""
    contact = await require_in_team(db, Contact, contact_id, team_id=team_id)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("account_id"):
        await require_in_team(db, Account, changes["account_id"], team_id=team_id)
    if "email" in changes and changes["email"].lower() != contact.email.lower():
        await _require_unused_email(db, changes["email"], team_id=team_id)

    # Consent to be texted belongs to a phone number, not to a person.
    if "phone" in changes and changes["phone"] != contact.phone and "consent_sms" not in changes:
        changes["consent_sms"] = False
    for channel in ("email", "sms"):
        granted = changes.pop(f"consent_{channel}", None)
        if granted is not None and granted != getattr(contact, f"consent_{channel}"):
            await record_consent(db, contact, channel=channel, granted=granted, source="user", actor_id=actor_id)
    for field, value in changes.items():
        setattr(contact, field, value)
    is_new_hot_lead = await apply_lead_score(db, contact, actor_id=actor_id)
    await _audit(
        db, contact, "contact.updated", actor_id=actor_id, updated_fields=sorted(payload.model_fields_set)
    )
    await db.commit()
    await emit_event("contact.updated", {"contact_id": str(contact.id), "team_id": str(team_id)})
    if is_new_hot_lead:
        await announce_hot_lead(contact)
    return contact


async def delete_contact(db: AsyncSession, contact_id: UUID, *, team_id: UUID, actor_id: str | None = None) -> None:
    """Delete a contact with its drafts and consent history."""
    contact = await require_in_team(db, Contact, contact_id, team_id=team_id)
    if await _ids_required_by_deals(db, [contact_id], team_id=team_id):
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This contact is the only party on a deal. Delete the deal or link it to an account first.",
        )
    await _audit(db, contact, "contact.deleted", actor_id=actor_id)
    await db.delete(contact)
    await db.commit()
    await emit_event("contact.deleted", {"contact_id": str(contact_id), "team_id": str(team_id)})


async def bulk_delete_contacts(
    db: AsyncSession, payload: BulkDeleteRequest, *, team_id: UUID, actor_id: str | None = None
) -> BulkOperationResponse:
    """Delete contacts, skipping any that are the only party on a deal."""
    ids = set(payload.ids)
    required = await _ids_required_by_deals(db, list(ids), team_id=team_id)
    contacts = list(
        await db.scalars(select(Contact).where(Contact.team_id == team_id, Contact.id.in_(ids - required)))
    )
    for contact in contacts:
        await _audit(db, contact, "contact.deleted", actor_id=actor_id)
        await db.delete(contact)
    await db.commit()
    return BulkOperationResponse(processed=len(contacts), skipped=len(ids) - len(contacts))


async def _ids_required_by_deals(db: AsyncSession, ids: list[UUID], *, team_id: UUID) -> set[UUID]:
    result = await db.scalars(
        select(Deal.contact_id).where(Deal.team_id == team_id, Deal.contact_id.in_(ids), Deal.account_id.is_(None))
    )
    return {contact_id for contact_id in result if contact_id is not None}


async def _require_unused_email(db: AsyncSession, email: str, *, team_id: UUID) -> None:
    query = select(Contact.id).where(Contact.team_id == team_id, func.lower(Contact.email) == email.lower())
    if await db.scalar(query) is not None:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="A contact with this email already exists.")


async def _audit(
    db: AsyncSession, contact: Contact, action: str, *, actor_id: str | None = None, **metadata: Any
) -> None:
    await log_audit(
        db,
        action=action,
        entity_type="contact",
        entity_id=str(contact.id),
        actor_type="user",
        actor_id=actor_id,
        team_id=contact.team_id,
        metadata={"name": contact.full_name, **metadata},
    )
