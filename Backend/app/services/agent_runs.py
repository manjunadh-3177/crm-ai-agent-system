"""Records of agent workflow runs."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import AsyncSessionLocal
from app.models import AgentRun


async def list_agent_runs(db: AsyncSession, *, team_id: UUID, limit: int = 50) -> list[AgentRun]:
    """Return recent runs, newest first."""
    result = await db.execute(
        select(AgentRun).where(AgentRun.team_id == team_id).order_by(AgentRun.created_at.desc()).limit(limit)
    )
    return list(result.scalars())


async def get_agent_run_or_404(db: AsyncSession, run_id: UUID, *, team_id: UUID) -> AgentRun:
    """Return one run."""
    run = await db.scalar(select(AgentRun).where(AgentRun.id == run_id, AgentRun.team_id == team_id))
    if run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent run not found.")
    return run


async def finish_runs_for_approval(db: AsyncSession, approval_id: UUID, *, status_value: str, result: str) -> None:
    """Close the run that was waiting for this approval. The caller commits."""
    await db.execute(
        update(AgentRun)
        .where(AgentRun.approval_id == approval_id)
        .values(status=status_value, result=result[:255])
        .execution_options(synchronize_session=False)
    )


async def fail_interrupted_runs() -> int:
    """Close runs that never finished because their process stopped."""
    async with AsyncSessionLocal() as db:
        result = await db.execute(
            update(AgentRun)
            .where(AgentRun.status == "running", AgentRun.created_at < datetime.now(UTC) - timedelta(minutes=15))
            .values(status="failed", result="Interrupted before it finished.")
            .returning(AgentRun.id)
            .execution_options(synchronize_session=False)
        )
        count = len(result.all())
        await db.commit()
        return count
