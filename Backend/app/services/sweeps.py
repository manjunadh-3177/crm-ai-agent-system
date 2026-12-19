"""Scheduled work that covers every team."""

from __future__ import annotations

import logging
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from sqlalchemy import select

from app.ai.workflows import PIPELINE_REVIEW, run_workflow
from app.core.db import AsyncSessionLocal, tenant_session
from app.models import Notification, Task, Team
from app.services.automations import run_trigger
from app.services.notifications import create_notification

logger = logging.getLogger("acufy.sweeps")


async def run_daily_sweep() -> dict[str, Any]:
    """Review every team's pipeline and flag overdue tasks. One failing team does not stop the rest."""
    async with AsyncSessionLocal() as db:
        team_ids = list(await db.scalars(select(Team.id).order_by(Team.created_at)))

    failed = 0
    for team_id in team_ids:
        try:
            async with tenant_session(team_id) as db:
                await run_workflow(db, PIPELINE_REVIEW, team_id=team_id, trigger="daily_review")
            await notify_overdue_tasks(team_id)
        except Exception:
            failed += 1
            logger.exception("The daily sweep failed for team %s", team_id)
    if failed:
        raise RuntimeError(f"The daily sweep failed for {failed} of {len(team_ids)} teams.")
    return {"status": "completed", "result": f"Reviewed {len(team_ids)} teams."}


async def notify_overdue_tasks(team_id: UUID) -> int:
    """Notify once for each task that became overdue."""
    async with tenant_session(team_id) as db:
        already_notified = select(Notification.entity_id).where(
            Notification.team_id == team_id,
            Notification.type == "task.overdue",
            Notification.created_at > datetime.now(UTC) - timedelta(days=30),
            Notification.entity_id.is_not(None),
        )
        notified = set(await db.scalars(already_notified))
        overdue = await db.scalars(
            select(Task).where(Task.team_id == team_id, Task.status == "open", Task.due_at < datetime.now(UTC))
        )
        tasks = [task for task in overdue if str(task.id) not in notified]
        for task in tasks:
            await create_notification(
                db,
                team_id=team_id,
                user_id=task.assigned_user_id,
                type="task.overdue",
                title="Task overdue",
                message=task.title,
                entity_type="task",
                entity_id=str(task.id),
            )
        await db.commit()

    for task in tasks:
        await run_trigger(
            team_id,
            "task.overdue",
            {
                "id": str(task.id),
                "priority": task.priority,
                "contact_id": str(task.contact_id) if task.contact_id else None,
                "deal_id": str(task.deal_id) if task.deal_id else None,
                "account_id": str(task.account_id) if task.account_id else None,
            },
        )
    return len(tasks)
