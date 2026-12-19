"""Notification routes."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Query, status

from app.models import Notification
from app.routers.deps import CurrentUser, Db
from app.schemas.crm import NotificationRead
from app.services import notifications

router = APIRouter(prefix="/notifications", tags=["notifications"])


@router.get("", response_model=list[NotificationRead])
async def get_notifications(
    db: Db,
    auth: CurrentUser,
    unread_only: bool = False,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> list[Notification]:
    """Return the user's notifications."""
    return await notifications.list_notifications(
        db, team_id=auth.team_id, user_id=auth.user_id, unread_only=unread_only, limit=limit
    )


@router.get("/unread-count")
async def get_unread_count(db: Db, auth: CurrentUser) -> dict[str, int]:
    """Return the number for the badge."""
    return {"unread_count": await notifications.count_unread(db, team_id=auth.team_id, user_id=auth.user_id)}


@router.post("/read-all")
async def post_read_all(db: Db, auth: CurrentUser) -> dict[str, int]:
    """Mark everything as read."""
    return {"updated": await notifications.mark_all_read(db, team_id=auth.team_id, user_id=auth.user_id)}


@router.post("/{notification_id}/read", response_model=NotificationRead)
async def post_read(notification_id: UUID, db: Db, auth: CurrentUser) -> Notification:
    """Mark one notification as read."""
    return await notifications.mark_notification_read(
        db, notification_id, team_id=auth.team_id, user_id=auth.user_id
    )


@router.delete("/{notification_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_notification(notification_id: UUID, db: Db, auth: CurrentUser) -> None:
    """Delete one notification."""
    await notifications.delete_notification(db, notification_id, team_id=auth.team_id, user_id=auth.user_id)
