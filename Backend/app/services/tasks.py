"""Task service layer."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import Select, case, or_, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.db import lock_key
from app.events import emit_event
from app.models import Task
from app.schemas.crm import TaskCreate, TaskUpdate
from app.services.audit import log_audit
from app.services.automations import run_trigger
from app.services.lookups import require_links_in_team

_PRIORITY_ORDER = case({"high": 0, "med": 1, "low": 2}, value=Task.priority, else_=3)


def _detail_query() -> Select[Task]:
    return select(Task).options(selectinload(Task.contact), selectinload(Task.deal), selectinload(Task.account))


async def list_tasks(
    db: AsyncSession,
    *,
    team_id: UUID,
    status_filter: str | None = None,
    priority_filter: str | None = None,
    assigned_user_id: str | None = None,
) -> list[Task]:
    """Return the team's tasks, the most urgent first."""
    query = _detail_query().where(Task.team_id == team_id)
    if status_filter:
        query = query.where(Task.status == status_filter)
    if priority_filter:
        query = query.where(Task.priority == priority_filter)
    if assigned_user_id:
        query = query.where(Task.assigned_user_id == assigned_user_id)
    result = await db.execute(query.order_by(Task.due_at.nulls_last(), _PRIORITY_ORDER, Task.created_at.desc()))
    return list(result.scalars())


async def get_my_tasks(db: AsyncSession, *, team_id: UUID, user_id: str, limit: int = 5) -> list[Task]:
    """Return the user's next open tasks."""
    result = await db.execute(
        _detail_query()
        .where(Task.team_id == team_id, Task.assigned_user_id == user_id, Task.status == "open")
        .order_by(Task.due_at.nulls_last(), _PRIORITY_ORDER)
        .limit(limit)
    )
    return list(result.scalars())


async def get_task_or_404(db: AsyncSession, task_id: UUID, *, team_id: UUID, lock: bool = False) -> Task:
    """Return a task or raise 404."""
    query = (
        _detail_query()
        .where(Task.id == task_id, Task.team_id == team_id)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update(of=Task)
    task = await db.scalar(query)
    if task is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Task not found.")
    return task


async def create_task(
    db: AsyncSession,
    payload: TaskCreate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
    actor_type: str = "user",
) -> Task:
    """Create a task."""
    await require_links_in_team(
        db,
        team_id=team_id,
        contact_id=payload.contact_id,
        deal_id=payload.deal_id,
        account_id=payload.account_id,
        user_id=payload.assigned_user_id,
    )
    task = Task(team_id=team_id, **_column_values(payload.model_dump()))
    db.add(task)
    await db.flush()
    await _audit(db, task, "task.created", actor_type=actor_type, actor_id=actor_id)
    await db.commit()
    await emit_event("task.created", {"id": str(task.id), "team_id": str(team_id)})
    return await get_task_or_404(db, task.id, team_id=team_id)


async def ensure_agent_task(
    db: AsyncSession,
    *,
    team_id: UUID,
    agent_key: str,
    repeat_after: timedelta | None = timedelta(days=7),
    title: str,
    description: str,
    priority: str,
    contact_id: UUID | None = None,
    deal_id: UUID | None = None,
    account_id: UUID | None = None,
    assigned_user_id: UUID | None = None,
) -> Task | None:
    """Create a task for a signal unless it already raised one. The caller commits.

    ``agent_key`` identifies the record and the signal. A finished task silences the signal for
    ``repeat_after``, or for good when that is None, so an agent does not recreate what a person
    just closed.
    """
    await lock_key(db, "agent-task", team_id, agent_key)
    query = select(Task.id).where(Task.team_id == team_id, Task.agent_key == agent_key)
    if repeat_after is not None:
        query = query.where(or_(Task.status == "open", Task.updated_at > datetime.now(UTC) - repeat_after))
    existing = await db.scalar(query.limit(1))
    if existing is not None:
        return None
    task = Task(
        team_id=team_id,
        agent_key=agent_key,
        title=title[:255],
        description=description[:2000],
        priority=priority,
        status="open",
        due_at=datetime.now(UTC) + timedelta(days=1),
        contact_id=contact_id,
        deal_id=deal_id,
        account_id=account_id,
        assigned_user_id=str(assigned_user_id) if assigned_user_id else None,
    )
    db.add(task)
    await db.flush()
    await _audit(db, task, "task.created", actor_type="ai")
    return task


async def update_task(
    db: AsyncSession,
    task_id: UUID,
    payload: TaskUpdate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Task:
    """Change a task."""
    task = await get_task_or_404(db, task_id, team_id=team_id, lock=True)
    changes = payload.model_dump(exclude_unset=True)
    await require_links_in_team(
        db,
        team_id=team_id,
        contact_id=changes.get("contact_id"),
        deal_id=changes.get("deal_id"),
        account_id=changes.get("account_id"),
        user_id=changes.get("assigned_user_id"),
    )
    completed = changes.get("status") == "done" and task.status != "done"
    for field, value in _column_values(changes).items():
        setattr(task, field, value)
    await _audit(db, task, "task.updated", actor_id=actor_id, updated_fields=sorted(changes))
    await db.commit()
    await emit_event("task.updated", {"id": str(task.id), "team_id": str(team_id)})
    if completed:
        await _announce_completed(task)
    return await get_task_or_404(db, task.id, team_id=team_id)


async def mark_done(db: AsyncSession, task_id: UUID, *, team_id: UUID, actor_id: str | None = None) -> Task:
    """Complete a task. Completing it twice has no further effect."""
    task = await get_task_or_404(db, task_id, team_id=team_id, lock=True)
    if task.status == "done":
        return task
    return await update_task(db, task_id, TaskUpdate(status="done"), team_id=team_id, actor_id=actor_id)


async def delete_task(db: AsyncSession, task_id: UUID, *, team_id: UUID, actor_id: str | None = None) -> None:
    """Delete a task."""
    task = await get_task_or_404(db, task_id, team_id=team_id, lock=True)
    await _audit(db, task, "task.deleted", actor_id=actor_id)
    await db.delete(task)
    await db.commit()
    await emit_event("task.deleted", {"id": str(task_id), "team_id": str(team_id)})


async def _announce_completed(task: Task) -> None:
    await run_trigger(
        task.team_id,
        "task.completed",
        {
            "id": str(task.id),
            "priority": task.priority,
            "contact_id": str(task.contact_id) if task.contact_id else None,
            "deal_id": str(task.deal_id) if task.deal_id else None,
            "account_id": str(task.account_id) if task.account_id else None,
        },
    )


def _column_values(values: dict[str, Any]) -> dict[str, Any]:
    if values.get("assigned_user_id") is not None:
        values["assigned_user_id"] = str(values["assigned_user_id"])
    return values


async def _audit(
    db: AsyncSession,
    task: Task,
    action: str,
    *,
    actor_type: str = "user",
    actor_id: str | None = None,
    **metadata: Any,
) -> None:
    await log_audit(
        db,
        action=action,
        entity_type="task",
        entity_id=str(task.id),
        actor_type=actor_type,
        actor_id=actor_id,
        team_id=task.team_id,
        metadata={"title": task.title, "deal_id": str(task.deal_id) if task.deal_id else None, **metadata},
    )
