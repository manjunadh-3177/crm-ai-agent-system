"""Activity feed and audit log routes."""

from typing import Annotated

from fastapi import APIRouter, Query

from app.models import AuditLog
from app.routers.deps import Admin, CurrentUser, Db
from app.schemas.admin import AuditLogRead
from app.schemas.crm import ActivityFeedItem
from app.services.activity import get_activity_feed
from app.services.audit import list_audit_logs

router = APIRouter(tags=["activity"])


@router.get("/activity-feed", response_model=list[ActivityFeedItem])
async def get_feed(
    db: Db, auth: CurrentUser, limit: Annotated[int, Query(ge=1, le=200)] = 50
) -> list[ActivityFeedItem]:
    """Return recent actions and notes."""
    return await get_activity_feed(db, team_id=auth.team_id, limit=limit)


@router.get("/audit-logs", response_model=list[AuditLogRead])
async def get_audit_logs(
    db: Db,
    auth: Admin,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
    offset: Annotated[int, Query(ge=0)] = 0,
) -> list[AuditLog]:
    """Return the audit trail, newest first."""
    return await list_audit_logs(db, team_id=auth.team_id, limit=limit, offset=offset)
