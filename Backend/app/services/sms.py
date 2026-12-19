"""SMS conversations: sending, the inbox and the inbound Twilio webhook."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from uuid import UUID

from fastapi import HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.agents.compliance import check_message, record_check
from app.core.config import get_settings
from app.core.db import AsyncSessionLocal, tenant_session
from app.events import emit_event
from app.models import Contact, SMSMessage, Team
from app.providers.messaging import (
    ProviderNotConfiguredError,
    SendResult,
    get_sms_provider,
    is_valid_twilio_signature,
)
from app.schemas.crm import SMSAssignContactRequest, SMSCreateTaskRequest, SMSMessageSend, TaskCreate
from app.services.audit import log_audit
from app.services.consent import record_consent
from app.services.deal_activity import record_deal_activity
from app.services.notifications import create_notification
from app.services.phone import try_normalize_phone
from app.services.tasks import create_task

logger = logging.getLogger("acufy.sms")

# Carriers define these as whole-message keywords, so "please stop by" is not an opt-out.
OPT_OUT_KEYWORDS = frozenset({"stop", "stopall", "unsubscribe", "cancel", "end", "quit", "optout", "revoke"})
OPT_IN_KEYWORDS = frozenset({"start", "unstop"})


# --- Sending ------------------------------------------------------------------


def build_outbound_sms(contact: Contact, *, body: str) -> SMSMessage:
    """Create the record for a text to a contact."""
    from_number = try_normalize_phone(get_settings().twilio_phone_number) or "+15005550006"
    to_number = contact.phone or ""
    return SMSMessage(
        team_id=contact.team_id,
        contact_id=contact.id,
        direction="outbound",
        thread_id=build_thread_id(contact.team_id, to_number),
        from_number=from_number,
        to_number=to_number,
        body=body,
        status="Queued",
        is_read=True,
    )


async def transmit_sms(message: SMSMessage) -> SendResult:
    """Hand a message to the provider and store the outcome on the record."""
    try:
        result = await get_sms_provider().send_sms(to=message.to_number, body=message.body)
    except ProviderNotConfiguredError as exc:
        result = SendResult(False, "sms", detail=str(exc))
    except Exception:
        logger.exception("SMS delivery crashed")
        result = SendResult(False, "sms", detail="The text could not be sent because of an internal error.")
    message.status = "Sent" if result.success else "Failed"
    message.provider_sid = result.message_id
    message.error_detail = None if result.success else result.detail
    message.sent_at = datetime.now(UTC) if result.success else None
    return result


async def send_sms(
    db: AsyncSession,
    payload: SMSMessageSend,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> SMSMessage:
    """Send a text that a person wrote. It must pass the same compliance rules as AI drafts."""
    query = select(Contact).where(Contact.team_id == team_id, Contact.phone == payload.to_number)
    if payload.contact_id is not None:
        query = query.where(Contact.id == payload.contact_id)
    contact = await db.scalar(query.order_by(Contact.created_at).limit(1))
    if contact is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="No contact has this number. Add it to a contact who agreed to receive texts first.",
        )

    team = await db.get_one(Team, team_id)
    compliance = check_message(
        contact=contact, team=team, subject="", body=payload.body, channel="sms", stage="send"
    )
    # A short reply such as "Yes, 3pm" is fine when a person wrote it.
    blocking = [item for item in compliance.findings if item.severity == "block" and item.rule != "content"]
    record_check(db, compliance, team_id=team_id, contact_id=contact.id, channel="sms", stage="send")
    if blocking:
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail=" ".join(item.message for item in blocking)
        )

    message = build_outbound_sms(contact, body=payload.body)
    db.add(message)
    await db.commit()

    result = await transmit_sms(message)
    await log_audit(
        db,
        action="sms.sent" if result.success else "sms.failed",
        entity_type="sms_message",
        entity_id=str(message.id),
        actor_type="user",
        actor_id=actor_id,
        team_id=team_id,
        metadata={"contact_id": str(contact.id), "detail": result.detail},
    )
    if result.success:
        await record_deal_activity(db, team_id=team_id, contact_id=contact.id)
    await db.commit()
    await emit_event("sms.updated", {"sms_id": str(message.id), "team_id": str(team_id)})
    return await get_sms_or_404(db, message.id, team_id=team_id)


# --- Inbox --------------------------------------------------------------------


def build_thread_id(team_id: UUID, remote_number: str) -> str:
    """All messages between a team and one number belong to one thread."""
    return f"{team_id}:{remote_number}"


async def list_sms(
    db: AsyncSession,
    *,
    team_id: UUID,
    direction: str | None = None,
    limit: int = 100,
) -> list[SMSMessage]:
    """Return recent messages, newest first."""
    query = select(SMSMessage).options(selectinload(SMSMessage.contact)).where(SMSMessage.team_id == team_id)
    if direction:
        query = query.where(SMSMessage.direction == direction)
    result = await db.execute(query.order_by(SMSMessage.created_at.desc()).limit(limit))
    return list(result.scalars())


async def get_sms_or_404(db: AsyncSession, sms_id: UUID, *, team_id: UUID) -> SMSMessage:
    message = await db.scalar(
        select(SMSMessage)
        .options(selectinload(SMSMessage.contact))
        .where(SMSMessage.id == sms_id, SMSMessage.team_id == team_id)
        .execution_options(populate_existing=True)
    )
    if message is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Text message not found.")
    return message


async def mark_sms_read(db: AsyncSession, sms_id: UUID, *, team_id: UUID) -> SMSMessage:
    """Mark a message as read."""
    message = await get_sms_or_404(db, sms_id, team_id=team_id)
    if not message.is_read:
        message.is_read = True
        message.read_at = datetime.now(UTC)
        await db.commit()
        await emit_event("sms.updated", {"sms_id": str(message.id), "team_id": str(team_id)})
    return message


async def assign_sms_contact(
    db: AsyncSession,
    sms_id: UUID,
    payload: SMSAssignContactRequest,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> SMSMessage:
    """Link a message from an unknown number to a contact."""
    message = await get_sms_or_404(db, sms_id, team_id=team_id)
    contact = await db.get(Contact, payload.contact_id)
    if contact is None or contact.team_id != team_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Contact not found.")
    message.contact_id = contact.id
    await log_audit(
        db,
        action="sms.contact_assigned",
        entity_type="sms_message",
        entity_id=str(message.id),
        actor_type="user",
        actor_id=actor_id,
        team_id=team_id,
        metadata={"contact_id": str(contact.id)},
    )
    await db.commit()
    await emit_event("sms.updated", {"sms_id": str(message.id), "team_id": str(team_id)})
    return await get_sms_or_404(db, sms_id, team_id=team_id)


async def create_task_from_sms(
    db: AsyncSession,
    sms_id: UUID,
    payload: SMSCreateTaskRequest,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> dict[str, str]:
    """Turn a message into a follow-up task."""
    message = await get_sms_or_404(db, sms_id, team_id=team_id)
    remote_number = message.from_number if message.direction == "inbound" else message.to_number
    who = message.contact.full_name if message.contact else remote_number
    task = await create_task(
        db,
        TaskCreate(
            title=(payload.title or "").strip() or f"Reply to {who}",
            description=message.body[:2000],
            contact_id=message.contact_id,
        ),
        team_id=team_id,
        actor_id=actor_id,
    )
    return {"status": "created", "task_id": str(task.id)}


# --- Inbound webhook ----------------------------------------------------------


async def receive_twilio_message(request: Request) -> None:
    """Verify and store an inbound text. Raises 403 unless Twilio signed the request."""
    settings = get_settings()
    form = await request.form()
    params = [(key, value) for key, value in form.multi_items() if isinstance(value, str)]
    token = settings.twilio_auth_token.get_secret_value() if settings.twilio_auth_token else ""
    # Use the configured URL: behind a proxy, the URL we see differs from the one Twilio signed.
    url = settings.twilio_inbound_webhook_url or f"{settings.public_api_url.rstrip('/')}/api/v1/twilio/webhook"
    if not token or not is_valid_twilio_signature(
        auth_token=token, url=url, params=params, signature=request.headers.get("X-Twilio-Signature", "")
    ):
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Invalid signature.")

    fields = dict(params)
    from_number = try_normalize_phone(fields.get("From"))
    to_number = try_normalize_phone(fields.get("To"))
    if from_number is None or to_number is None:
        return
    await _store_inbound(
        from_number=from_number,
        to_number=to_number,
        body=fields.get("Body", "").strip(),
        provider_sid=fields.get("MessageSid") or None,
    )


async def _store_inbound(*, from_number: str, to_number: str, body: str, provider_sid: str | None) -> None:
    keyword = body.lower().strip(" .!")
    if keyword in OPT_OUT_KEYWORDS or keyword in OPT_IN_KEYWORDS:
        await _apply_consent_keyword(from_number, granted=keyword in OPT_IN_KEYWORDS)

    team_id = await _find_inbound_team(from_number)
    if team_id is None:
        logger.warning("Ignored an inbound text: the sender does not match exactly one team")
        return

    async with tenant_session(team_id) as db:
        if provider_sid and await db.scalar(select(SMSMessage.id).where(SMSMessage.provider_sid == provider_sid)):
            return  # Twilio retried a message that is already stored.
        contact = await db.scalar(
            select(Contact)
            .where(Contact.team_id == team_id, Contact.phone == from_number)
            .order_by(Contact.created_at)
            .limit(1)
        )
        message = SMSMessage(
            team_id=team_id,
            contact_id=contact.id if contact else None,
            direction="inbound",
            thread_id=build_thread_id(team_id, from_number),
            from_number=from_number,
            to_number=to_number,
            body=body or "(empty message)",
            status="Received",
            provider_sid=provider_sid,
            received_at=datetime.now(UTC),
            is_read=False,
            agent_suggestion=suggest_reply_action(body),
        )
        db.add(message)
        await db.flush()
        await log_audit(
            db,
            action="sms.received",
            entity_type="sms_message",
            entity_id=str(message.id),
            actor_type="contact",
            team_id=team_id,
            metadata={"contact_id": str(contact.id) if contact else None},
        )
        await create_notification(
            db,
            team_id=team_id,
            type="sms.inbound",
            title="New text message",
            message=f"{contact.full_name if contact else from_number}: {message.body[:120]}",
            entity_type="sms_message",
            entity_id=str(message.id),
        )
        if contact is not None:
            await record_deal_activity(db, team_id=team_id, contact_id=contact.id)
        await db.commit()
        await emit_event("sms.received", {"sms_id": str(message.id), "team_id": str(team_id)})


async def _apply_consent_keyword(phone: str, *, granted: bool) -> None:
    """STOP and START apply to the sending number, so they cover every contact with this phone."""
    async with AsyncSessionLocal() as db:
        contacts = await db.scalars(select(Contact).where(Contact.phone == phone, Contact.consent_sms.is_not(granted)))
        for contact in contacts:
            await record_consent(db, contact, channel="sms", granted=granted, source="sms_keyword")
        await db.commit()


async def _find_inbound_team(from_number: str) -> UUID | None:
    """Find the team that last texted this number, or the only team that knows it."""
    async with AsyncSessionLocal() as db:
        recent = await db.scalar(
            select(SMSMessage.team_id)
            .where(SMSMessage.direction == "outbound", SMSMessage.to_number == from_number)
            .order_by(SMSMessage.created_at.desc())
            .limit(1)
        )
        if recent is not None:
            return recent
        teams = list(await db.scalars(select(Contact.team_id).where(Contact.phone == from_number).distinct().limit(2)))
        return teams[0] if len(teams) == 1 else None


def suggest_reply_action(body: str) -> str:
    """Suggest what to do with an inbound text. Suggestions never act on their own."""
    text = body.lower()
    if text.strip(" .!") in OPT_OUT_KEYWORDS:
        return "Opted out of texts. No further texts can be sent."
    if any(word in text for word in ("price", "pricing", "quote", "cost", "proposal")):
        return "Asking about pricing. Check the deal's line items, then generate a proposal."
    if any(word in text for word in ("meeting", "meet", "schedule", "call", "demo")):
        return "Wants to talk. Use the meeting scheduler to find a time."
    if "interest" in text:
        return "Showing interest. Reply soon and suggest a next step."
    return "Review and reply."
