"""Activity feed."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import AuditLog, Note
from app.schemas.crm import ActivityFeedItem
from app.services.audit import describe_action


async def get_activity_feed(db: AsyncSession, *, team_id: UUID, limit: int = 50) -> list[ActivityFeedItem]:
    """Return recent actions and notes together, newest first."""
    logs = await db.scalars(
        select(AuditLog)
        # The note itself is in the feed, so its audit row would repeat it.
        .where(AuditLog.team_id == team_id, AuditLog.action != "note.created")
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    items = [
        ActivityFeedItem(
            id=log.id,
            type="audit_log",
            time=log.created_at,
            title=log.action,
            description=describe_action(log),
            actor_id=log.actor_id,
            entity_type=log.entity_type,
            entity_id=log.entity_id,
            metadata_json=log.metadata_json,
        )
        for log in logs
    ]
    notes = await db.scalars(
        select(Note).where(Note.team_id == team_id).order_by(Note.created_at.desc()).limit(limit)
    )
    items += [
        ActivityFeedItem(
            id=note.id,
            type="note",
            time=note.created_at,
            title="Note added",
            description=note.body,
            actor_id=note.created_by_user_id,
            entity_type=note.entity_type,
            entity_id=str(note.entity_id),
        )
        for note in notes
    ]
    return sorted(items, key=lambda item: item.time, reverse=True)[:limit]
