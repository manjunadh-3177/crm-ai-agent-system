"""Deliver approved messages. This is the only code that sends AI-written text to a customer."""

from __future__ import annotations

import logging
from datetime import UTC, datetime
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.compliance import record_check
from app.core.db import AsyncSessionLocal
from app.models import AgentApproval, EmailMessage, Team
from app.providers.messaging import ProviderNotConfiguredError, SendResult, get_email_provider
from app.services.agent_runs import finish_runs_for_approval
from app.services.approvals import (
    STUCK_AFTER,
    announce_update,
    check_for_sending,
    is_expired,
    load_approval_for_update,
)
from app.services.audit import log_audit
from app.services.deal_activity import record_deal_activity
from app.services.message_content import render_email, render_sms
from app.services.notifications import create_notification
from app.services.sms import build_outbound_sms, transmit_sms

logger = logging.getLogger("acufy.delivery")


async def deliver_approval(db: AsyncSession, *, approval_id: UUID, team_id: UUID) -> dict[str, Any]:
    """Send one approved message at most once.

    The approval is claimed (queued -> sending) and committed before the provider is called,
    so a second job for the same approval finds nothing to do.
    """
    approval = await load_approval_for_update(db, approval_id, team_id=team_id)
    if approval.status != "approved" or approval.execution_status != "queued":
        await db.rollback()
        return {"status": "skipped", "result": "Not waiting to be sent."}

    team = await db.get_one(Team, team_id, populate_existing=True)
    channel: Literal["email", "sms"] = "sms" if approval.type == "sms" else "email"
    compliance = check_for_sending(approval, team, channel)
    record_check(
        db,
        compliance,
        team_id=team_id,
        contact_id=approval.contact_id,
        channel=channel,
        stage="send",
        approval_id=approval.id,
    )
    if not compliance.passed or is_expired(approval):
        reason = compliance.block_reason or "The approval expired before it was sent. Retry to review it again."
        return await _finish(db, approval, "blocked", SendResult(False, "compliance", detail=reason))

    approval.execution_status = "sending"
    approval.execution_detail = "Sending."
    await db.commit()
    await announce_update(approval)

    result = await (_send_sms(db, approval) if channel == "sms" else _send_email(db, approval, team))
    approval = await load_approval_for_update(db, approval_id, team_id=team_id)
    return await _finish(db, approval, "sent" if result.success else "failed", result)


async def _send_email(db: AsyncSession, approval: AgentApproval, team: Team) -> SendResult:
    contact = approval.contact
    content = render_email(approval.draft, contact=contact, team=team)
    # The provider drops a repeat of the same key, which makes a retry after a timeout safe.
    key = f"approval-{approval.id}-{int((approval.decided_at or approval.created_at).timestamp())}"
    try:
        result = await get_email_provider().send_email(to=contact.email, content=content, idempotency_key=key)
    except ProviderNotConfiguredError as exc:
        result = SendResult(False, "email", detail=str(exc))
    except Exception:
        logger.exception("Email delivery crashed for approval %s", approval.id)
        result = SendResult(False, "email", detail="The email could not be sent because of an internal error.")
    db.add(
        EmailMessage(
            team_id=approval.team_id,
            contact_id=approval.contact_id,
            deal_id=approval.deal_id,
            approval_id=approval.id,
            direction="outbound",
            recipient_email=contact.email,
            subject=content.subject,
            body=content.text,
            provider_message_id=result.message_id,
            status="sent" if result.success else "failed",
            error_detail=None if result.success else result.detail,
        )
    )
    return result


async def _send_sms(db: AsyncSession, approval: AgentApproval) -> SendResult:
    message = build_outbound_sms(approval.contact, body=render_sms(approval.draft))
    db.add(message)
    return await transmit_sms(message)


async def _finish(db: AsyncSession, approval: AgentApproval, outcome: str, result: SendResult) -> dict[str, Any]:
    approval.execution_status = outcome
    approval.execution_detail = result.detail[:1000]
    approval.executed_at = datetime.now(UTC)
    approval.provider_message_id = result.message_id
    await log_audit(
        db,
        action=f"{approval.type}.{outcome}",
        entity_type="agent_approval",
        entity_id=str(approval.id),
        actor_type="system",
        team_id=approval.team_id,
        metadata={
            "contact_id": str(approval.contact_id),
            "deal_id": str(approval.deal_id) if approval.deal_id else None,
            "provider": result.provider,
            "detail": result.detail,
        },
    )
    if outcome == "sent":
        await record_deal_activity(
            db, team_id=approval.team_id, deal_id=approval.deal_id, contact_id=approval.contact_id
        )
    else:
        await create_notification(
            db,
            team_id=approval.team_id,
            type=f"{approval.type}.failed",
            title="Message not sent",
            message=f"The message to {approval.contact.full_name} was not sent. {result.detail}",
            entity_type="agent_approval",
            entity_id=str(approval.id),
        )
    await finish_runs_for_approval(
        db,
        approval.id,
        status_value="completed" if outcome == "sent" else "failed",
        result="Approved and sent." if outcome == "sent" else f"Not sent: {result.detail}",
    )
    await db.commit()
    await announce_update(approval)
    return {"status": outcome, "result": result.detail}


async def fail_stuck_deliveries() -> int:
    """Mark interrupted deliveries as failed in every team, so that a person can decide what to do."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            select(AgentApproval)
            .where(
                AgentApproval.status == "approved",
                AgentApproval.execution_status.in_(("queued", "sending")),
                AgentApproval.updated_at < datetime.now(UTC) - STUCK_AFTER,
            )
            .with_for_update(skip_locked=True)
        )
        approvals = list(result.scalars())
        for approval in approvals:
            was_sending = approval.execution_status == "sending"
            approval.execution_status = "failed"
            approval.executed_at = datetime.now(UTC)
            approval.execution_detail = (
                "Delivery was interrupted and the message may already have been sent. Check before retrying."
                if was_sending
                else "Delivery never started. You can retry it."
            )
            await log_audit(
                db,
                action=f"{approval.type}.failed",
                entity_type="agent_approval",
                entity_id=str(approval.id),
                actor_type="system",
                team_id=approval.team_id,
                metadata={"detail": approval.execution_detail},
            )
            await finish_runs_for_approval(
                db, approval.id, status_value="failed", result=f"Not sent: {approval.execution_detail}"
            )
        await db.commit()
    for approval in approvals:
        await announce_update(approval)
    return len(approvals)
