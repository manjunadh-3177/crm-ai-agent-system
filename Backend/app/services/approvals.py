"""Human approval for every AI-written message.

Lifecycle: pending -> approved or rejected. An approved message then moves through
queued -> sending -> sent, failed or blocked, or is cancelled while still queued.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.agents.compliance import check_message, record_check
from app.ai.compliance import ComplianceResult
from app.ai.compliance.rules import Channel
from app.core.config import get_settings
from app.events import emit_event
from app.jobs import dispatch_job
from app.models import AgentApproval, Contact, EmailDraft, Team
from app.schemas.ai import (
    AgentApprovalDecisionResponse,
    AgentApprovalListItem,
    DraftContent,
    DraftEmailResponse,
    DraftEmailUpdateRequest,
)
from app.services.agent_runs import finish_runs_for_approval
from app.services.audit import log_audit
from app.services.automations import run_trigger
from app.services.message_content import render_sms
from app.services.notifications import create_notification

HISTORY_LIMIT = 200
# After this long a queued or sending message is considered interrupted.
STUCK_AFTER = timedelta(minutes=10)


# --- Creating drafts ----------------------------------------------------------


async def request_approval(
    db: AsyncSession,
    *,
    contact: Contact,
    team: Team,
    draft: DraftContent,
    source: str,
    deal_id: UUID | None = None,
    actor_id: str | None = None,
) -> tuple[AgentApproval | None, ComplianceResult]:
    """Store a draft for review, or refuse it when it breaks a compliance rule.

    The caller commits in both cases, then calls ``announce_approval`` if one was created.
    """
    result = check_message(contact=contact, team=team, subject=draft.subject, body=draft.body)
    if not result.passed:
        record_check(db, result, team_id=team.id, contact_id=contact.id, channel="email", stage="draft")
        await log_audit(
            db,
            action="compliance.blocked",
            entity_type="contact",
            entity_id=str(contact.id),
            actor_type="ai",
            actor_id=actor_id,
            team_id=team.id,
            metadata={"reason": result.block_reason, "deal_id": str(deal_id) if deal_id else None},
        )
        return None, result

    email_draft = EmailDraft(
        team_id=team.id,
        contact_id=contact.id,
        deal_id=deal_id,
        subject=draft.subject.strip(),
        body=draft.body.strip(),
    )
    db.add(email_draft)
    await db.flush()
    approval = AgentApproval(
        team_id=team.id,
        contact_id=contact.id,
        deal_id=deal_id,
        draft_id=email_draft.id,
        type="email",
        source=source,
        status="pending",
    )
    db.add(approval)
    await db.flush()
    record_check(
        db, result, team_id=team.id, contact_id=contact.id, channel="email", stage="draft", approval_id=approval.id
    )
    await _audit(db, approval, "approval.created", actor_type="ai", actor_id=actor_id, source=source)
    await create_notification(
        db,
        team_id=team.id,
        type="approval.pending",
        title="Draft ready for review",
        message=f"Review the {source.replace('_', ' ')} email to {contact.full_name}.",
        entity_type="agent_approval",
        entity_id=str(approval.id),
    )
    return approval, result


async def announce_approval(approval: AgentApproval) -> None:
    """Tell connected clients about a new draft. Call after committing."""
    await emit_event("approval.created", _event_payload(approval))


async def update_draft(
    db: AsyncSession,
    *,
    approval_id: UUID,
    team_id: UUID,
    payload: DraftEmailUpdateRequest,
    actor_id: str | None = None,
) -> DraftEmailResponse:
    """Edit a pending draft. Problems are returned as warnings and enforced when approving."""
    approval = await load_approval_for_update(db, approval_id, team_id=team_id)
    _require_pending(approval)
    team = await db.get_one(Team, team_id)
    approval.draft.subject = payload.subject.strip()
    approval.draft.body = payload.body.strip()
    result = check_message(
        contact=approval.contact,
        team=team,
        subject=approval.draft.subject,
        body=approval.draft.body,
    )
    await _audit(db, approval, "draft.updated", actor_id=actor_id)
    await db.commit()
    return DraftEmailResponse(
        approval_id=approval.id,
        subject=approval.draft.subject,
        body=approval.draft.body,
        warnings=[finding.message for finding in result.findings],
    )


# --- Reading ------------------------------------------------------------------


async def list_pending_approvals(db: AsyncSession, *, team_id: UUID) -> list[AgentApprovalListItem]:
    """Return drafts waiting for a decision, newest first."""
    result = await db.execute(
        _detail_query()
        .where(AgentApproval.team_id == team_id, AgentApproval.status == "pending")
        .order_by(AgentApproval.created_at.desc())
    )
    return [_to_list_item(approval) for approval in result.scalars()]


async def list_approval_history(db: AsyncSession, *, team_id: UUID) -> list[AgentApprovalListItem]:
    """Return recent decisions and their delivery status."""
    result = await db.execute(
        _detail_query()
        .where(AgentApproval.team_id == team_id, AgentApproval.status != "pending")
        .order_by(AgentApproval.decided_at.desc().nulls_last())
        .limit(HISTORY_LIMIT)
    )
    return [_to_list_item(approval) for approval in result.scalars()]


# --- Decisions ----------------------------------------------------------------


async def approve(
    db: AsyncSession,
    *,
    approval_id: UUID,
    team_id: UUID,
    actor_id: str | None = None,
    notes: str | None = None,
    channel: Channel = "email",
) -> AgentApprovalDecisionResponse:
    """Approve a draft for one channel and hand it to delivery."""
    approval = await load_approval_for_update(db, approval_id, team_id=team_id)
    _require_pending(approval)
    team = await db.get_one(Team, team_id)
    result = check_for_sending(approval, team, channel)
    record_check(
        db,
        result,
        team_id=team_id,
        contact_id=approval.contact_id,
        channel=channel,
        stage="send",
        approval_id=approval.id,
    )
    if not result.passed:
        await _audit(db, approval, "compliance.blocked", actor_type="system", reason=result.block_reason)
        await db.commit()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=result.block_reason)

    approval.type = channel
    approval.status = "approved"
    approval.decided_at = datetime.now(UTC)
    approval.decision_notes = notes
    approval.execution_status = "queued"
    approval.execution_detail = "Waiting to be sent."
    await _audit(db, approval, "approval.approved", actor_id=actor_id, channel=channel, notes=notes)
    await db.commit()

    response = _to_decision(approval)
    await _dispatch(approval)
    await run_trigger(
        team_id,
        "approval.approved",
        {
            "id": str(approval.id),
            "contact_id": str(approval.contact_id),
            "deal_id": str(approval.deal_id) if approval.deal_id else None,
        },
    )
    return response


async def reject(
    db: AsyncSession,
    *,
    approval_id: UUID,
    team_id: UUID,
    actor_id: str | None = None,
    notes: str | None = None,
) -> AgentApprovalDecisionResponse:
    """Reject a draft. Nothing is sent."""
    approval = await load_approval_for_update(db, approval_id, team_id=team_id)
    _require_pending(approval)
    approval.status = "rejected"
    approval.decided_at = datetime.now(UTC)
    approval.decision_notes = notes
    await _audit(db, approval, "approval.rejected", actor_id=actor_id, notes=notes)
    await finish_runs_for_approval(db, approval.id, status_value="completed", result="Draft rejected.")
    await db.commit()
    await announce_update(approval)
    return _to_decision(approval)


async def retry_delivery(
    db: AsyncSession,
    *,
    approval_id: UUID,
    team_id: UUID,
    actor_id: str | None = None,
) -> AgentApprovalDecisionResponse:
    """Send again after a failure. An approval that is too old goes back to review instead."""
    approval = await load_approval_for_update(db, approval_id, team_id=team_id)
    if approval.status != "approved" or approval.execution_status == "sent":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Only an unsent, approved message can be retried."
        )
    in_progress = approval.execution_status in {"queued", "sending"}
    if in_progress and approval.updated_at > datetime.now(UTC) - STUCK_AFTER:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This message is already being sent.")

    if is_expired(approval):
        approval.status = "pending"
        approval.decided_at = None
        approval.decision_notes = None
        approval.execution_status = None
        approval.execution_detail = None
        await _audit(db, approval, "approval.expired", actor_id=actor_id)
        await db.commit()
        await announce_update(approval)
        return _to_decision(approval)

    approval.execution_status = "queued"
    approval.execution_detail = "Waiting to be sent again."
    approval.executed_at = None
    await _audit(db, approval, "approval.retried", actor_id=actor_id)
    await db.commit()
    response = _to_decision(approval)
    await _dispatch(approval)
    return response


async def cancel_delivery(
    db: AsyncSession,
    *,
    approval_id: UUID,
    team_id: UUID,
    actor_id: str | None = None,
) -> AgentApprovalDecisionResponse:
    """Stop a queued message. Once sending has started it cannot be taken back."""
    approval = await load_approval_for_update(db, approval_id, team_id=team_id)
    if approval.status != "approved" or approval.execution_status != "queued":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Only a queued message can be cancelled.")
    approval.execution_status = "cancelled"
    approval.executed_at = datetime.now(UTC)
    approval.execution_detail = "Cancelled before sending."
    await _audit(db, approval, "approval.cancelled", actor_id=actor_id)
    await finish_runs_for_approval(db, approval.id, status_value="completed", result="Delivery cancelled.")
    await db.commit()
    await announce_update(approval)
    return _to_decision(approval)


# --- Shared with delivery -----------------------------------------------------


async def load_approval_for_update(db: AsyncSession, approval_id: UUID, *, team_id: UUID) -> AgentApproval:
    """Load and lock an approval, so that two people or two jobs cannot act on it at once."""
    approval = await db.scalar(
        _detail_query()
        .where(AgentApproval.id == approval_id, AgentApproval.team_id == team_id)
        .with_for_update(of=AgentApproval)
        .execution_options(populate_existing=True)
    )
    if approval is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Approval not found.")
    return approval


def check_for_sending(approval: AgentApproval, team: Team, channel: Channel) -> ComplianceResult:
    """Run the full rule pack against the text that would be sent right now."""
    return check_message(
        contact=approval.contact,
        team=team,
        subject=approval.draft.subject,
        body=render_sms(approval.draft) if channel == "sms" else approval.draft.body,
        channel=channel,
        stage="send",
    )


def is_expired(approval: AgentApproval) -> bool:
    """An approval is only valid for a limited time after the decision."""
    max_age = timedelta(hours=get_settings().approval_max_age_hours)
    return approval.decided_at is None or approval.decided_at < datetime.now(UTC) - max_age


async def announce_update(approval: AgentApproval) -> None:
    """Tell connected clients that an approval changed. Call after committing."""
    await emit_event("approval.updated", _event_payload(approval))


# --- Internals ----------------------------------------------------------------


async def _dispatch(approval: AgentApproval) -> None:
    await announce_update(approval)
    await dispatch_job("deliver_approval_job", team_id=str(approval.team_id), approval_id=str(approval.id))


def _detail_query() -> Select[AgentApproval]:
    return select(AgentApproval).options(selectinload(AgentApproval.contact), selectinload(AgentApproval.draft))


def _require_pending(approval: AgentApproval) -> None:
    if approval.status != "pending":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"This draft was already {approval.status}.",
        )


async def _audit(
    db: AsyncSession,
    approval: AgentApproval,
    action: str,
    *,
    actor_type: str = "user",
    actor_id: str | None = None,
    **metadata: Any,
) -> None:
    await log_audit(
        db,
        action=action,
        entity_type="agent_approval",
        entity_id=str(approval.id),
        actor_type=actor_type,
        actor_id=actor_id,
        team_id=approval.team_id,
        metadata={
            "contact_id": str(approval.contact_id),
            "deal_id": str(approval.deal_id) if approval.deal_id else None,
            **{key: value for key, value in metadata.items() if value is not None},
        },
    )


def _event_payload(approval: AgentApproval) -> dict[str, Any]:
    return {
        "approval_id": str(approval.id),
        "team_id": str(approval.team_id),
        "contact_id": str(approval.contact_id),
        "deal_id": str(approval.deal_id) if approval.deal_id else None,
        "status": approval.status,
        "execution_status": approval.execution_status,
    }


def _to_list_item(approval: AgentApproval) -> AgentApprovalListItem:
    can_text = approval.contact.phone and approval.contact.consent_sms
    return AgentApprovalListItem(
        **_to_decision(approval).model_dump(),
        type=approval.type,
        source=approval.source,
        contact_id=approval.contact_id,
        deal_id=approval.deal_id,
        draft_id=approval.draft_id,
        created_at=approval.created_at,
        contact_name=approval.contact.full_name,
        subject=approval.draft.subject,
        body=approval.draft.body,
        sms_body=render_sms(approval.draft) if can_text else None,
    )


def _to_decision(approval: AgentApproval) -> AgentApprovalDecisionResponse:
    return AgentApprovalDecisionResponse(
        id=approval.id,
        status=approval.status,
        decided_at=approval.decided_at,
        decision_notes=approval.decision_notes,
        executed_at=approval.executed_at,
        execution_status=approval.execution_status,
        provider_message_id=approval.provider_message_id,
        execution_detail=approval.execution_detail,
    )
