"""Task routes."""

from uuid import UUID

from fastapi import APIRouter, status

from app.models import Task
from app.routers.deps import CurrentUser, Db
from app.schemas.crm import TaskCreate, TaskPriority, TaskRead, TaskStatus, TaskUpdate
from app.services import tasks

router = APIRouter(prefix="/tasks", tags=["tasks"])


@router.get("", response_model=list[TaskRead])
async def get_tasks(
    db: Db,
    auth: CurrentUser,
    status_filter: TaskStatus | None = None,
    priority_filter: TaskPriority | None = None,
    assigned_user_id: str | None = None,
) -> list[Task]:
    """Return the team's tasks."""
    return await tasks.list_tasks(
        db,
        team_id=auth.team_id,
        status_filter=status_filter,
        priority_filter=priority_filter,
        assigned_user_id=assigned_user_id,
    )


@router.get("/my", response_model=list[TaskRead])
async def get_my_tasks(db: Db, auth: CurrentUser) -> list[Task]:
    """Return the next open tasks assigned to the current user."""
    return await tasks.get_my_tasks(db, team_id=auth.team_id, user_id=auth.user_id)


@router.post("", response_model=TaskRead, status_code=status.HTTP_201_CREATED)
async def post_task(payload: TaskCreate, db: Db, auth: CurrentUser) -> Task:
    """Create a task."""
    return await tasks.create_task(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.patch("/{task_id}", response_model=TaskRead)
async def patch_task(task_id: UUID, payload: TaskUpdate, db: Db, auth: CurrentUser) -> Task:
    """Change a task."""
    return await tasks.update_task(db, task_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/{task_id}/done", response_model=TaskRead)
async def post_task_done(task_id: UUID, db: Db, auth: CurrentUser) -> Task:
    """Mark a task as done."""
    return await tasks.mark_done(db, task_id, team_id=auth.team_id, actor_id=auth.user_id)


@router.delete("/{task_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_task(task_id: UUID, db: Db, auth: CurrentUser) -> None:
    """Delete a task."""
    await tasks.delete_task(db, task_id, team_id=auth.team_id, actor_id=auth.user_id)
