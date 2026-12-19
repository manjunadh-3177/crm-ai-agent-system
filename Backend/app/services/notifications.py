"""In-app notifications.

A notification without a user is for the whole team. Reading or deleting a team notification
applies to everyone.
"""

from __future__ import annotations

from typing import cast
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import ColumnElement, CursorResult, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.models import Notification


async def create_notification(
    db: AsyncSession,
    *,
    team_id: UUID,
    type: str,
    title: str,
    message: str,
    user_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
) -> None:
    """Add a notification. The caller commits."""
    db.add(
        Notification(
            team_id=team_id,
            user_id=user_id,
            type=type,
            title=title[:255],
            message=message,
            entity_type=entity_type,
            entity_id=entity_id,
            is_read=False,
        )
    )
    await db.flush()


def _visible_to(team_id: UUID, user_id: str) -> ColumnElement[bool]:
    return (Notification.team_id == team_id) & or_(Notification.user_id.is_(None), Notification.user_id == user_id)


async def list_notifications(
    db: AsyncSession, *, team_id: UUID, user_id: str, unread_only: bool = False, limit: int = 50
) -> list[Notification]:
    """Return the user's notifications, newest first."""
    query = select(Notification).where(_visible_to(team_id, user_id))
    if unread_only:
        query = query.where(Notification.is_read.is_(False))
    result = await db.execute(query.order_by(Notification.created_at.desc()).limit(limit))
    return list(result.scalars())


async def mark_notification_read(
    db: AsyncSession, notification_id: UUID, *, team_id: UUID, user_id: str
) -> Notification:
    """Mark one notification as read."""
    notification = await db.scalar(
        select(Notification).where(_visible_to(team_id, user_id), Notification.id == notification_id)
    )
    if notification is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")
    notification.is_read = True
    await db.commit()
    return notification


async def mark_all_read(db: AsyncSession, *, team_id: UUID, user_id: str) -> int:
    """Mark everything as read and return how many changed."""
    result = await db.execute(
        update(Notification)
        .where(_visible_to(team_id, user_id), Notification.is_read.is_(False))
        .values(is_read=True)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    return cast(CursorResult, result).rowcount


async def delete_notification(db: AsyncSession, notification_id: UUID, *, team_id: UUID, user_id: str) -> None:
    """Delete one notification."""
    result = await db.execute(
        delete(Notification)
        .where(_visible_to(team_id, user_id), Notification.id == notification_id)
        .execution_options(synchronize_session=False)
    )
    await db.commit()
    if cast(CursorResult, result).rowcount == 0:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Notification not found.")


async def count_unread(db: AsyncSession, *, team_id: UUID, user_id: str) -> int:
    """Return the number for the badge."""
    query = (
        select(func.count())
        .select_from(Notification)
        .where(_visible_to(team_id, user_id), Notification.is_read.is_(False))
    )
    return await db.scalar(query) or 0
