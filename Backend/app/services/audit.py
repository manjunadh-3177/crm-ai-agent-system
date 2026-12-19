"""Audit log."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy import and_, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog
from app.schemas.crm import DealTimelineItem

_TIMELINE_LABELS = {
    "deal.created": "Deal created",
    "deal.updated": "Deal updated",
    "deal.stage_changed": "Stage changed",
    "deal.line_item.created": "Product added",
    "deal.line_item.updated": "Product updated",
    "deal.line_item.deleted": "Product removed",
    "stakeholder.created": "Stakeholder added",
    "stakeholder.deleted": "Stakeholder removed",
    "proposal.generated": "Proposal generated",
    "approval.created": "Draft ready for review",
    "approval.approved": "Draft approved",
    "approval.rejected": "Draft rejected",
    "compliance.blocked": "Draft blocked by a compliance rule",
    "email.sent": "Email sent",
    "email.failed": "Email not sent",
    "email.blocked": "Email blocked",
    "sms.sent": "Text message sent",
    "sms.failed": "Text message not sent",
    "sms.blocked": "Text message blocked",
    "meeting.created": "Meeting scheduled",
    "meeting.completed": "Meeting completed",
    "meeting.cancelled": "Meeting cancelled",
    "task.created": "Task created",
    "note.created": "Note added",
}


async def log_audit(
    db: AsyncSession,
    *,
    action: str,
    entity_type: str,
    actor_type: str,
    team_id: UUID,
    actor_id: str | None = None,
    entity_id: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> None:
    """Add an audit row to the current transaction, so it is saved only if the action is."""
    db.add(
        AuditLog(
            team_id=team_id,
            actor_type=actor_type,
            actor_id=actor_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            metadata_json={key: value for key, value in (metadata or {}).items() if value is not None},
        )
    )
    await db.flush()


async def list_audit_logs(db: AsyncSession, *, team_id: UUID, limit: int, offset: int = 0) -> list[AuditLog]:
    """Return audit rows, newest first."""
    result = await db.execute(
        select(AuditLog)
        .where(AuditLog.team_id == team_id)
        .order_by(AuditLog.created_at.desc(), AuditLog.id)
        .limit(limit)
        .offset(offset)
    )
    return list(result.scalars())


async def list_deal_timeline(db: AsyncSession, deal_id: UUID, *, team_id: UUID) -> list[DealTimelineItem]:
    """Return what happened on a deal, newest first."""
    result = await db.execute(
        select(AuditLog)
        .where(
            AuditLog.team_id == team_id,
            AuditLog.action.in_(_TIMELINE_LABELS),
            or_(
                and_(AuditLog.entity_type == "deal", AuditLog.entity_id == str(deal_id)),
                AuditLog.metadata_json["deal_id"].as_string() == str(deal_id),
            ),
        )
        .order_by(AuditLog.created_at.desc())
        .limit(100)
    )
    return [
        DealTimelineItem(id=log.id, type=log.action, time=log.created_at, description=describe_action(log))
        for log in result.scalars()
    ]


def describe_action(log: AuditLog) -> str:
    """Describe an audit row in plain words."""
    metadata = log.metadata_json or {}
    label = _TIMELINE_LABELS.get(log.action)
    if label is None:
        return log.action.replace(".", " ").replace("_", " ").capitalize() + "."
    if log.action == "deal.stage_changed" and metadata.get("from_stage"):
        return f"Moved from {metadata['from_stage']} to {metadata.get('to_stage')}."
    detail = metadata.get("title") or metadata.get("reason")
    return f"{label}: {detail}" if detail else f"{label}."
