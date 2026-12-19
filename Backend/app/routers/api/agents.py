"""The Agent Console."""

from typing import Any
from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from app.ai.agents import AGENT_NAMES
from app.ai.workflows import PIPELINE_REVIEW
from app.jobs import dispatch_job, list_team_jobs
from app.models import AgentRun
from app.routers.deps import Db, Manager
from app.schemas.graphs import AgentConsoleRead, AgentEventRead, AgentRunRead
from app.services import agent_console
from app.services.agent_runs import get_agent_run_or_404

router = APIRouter(prefix="/agents", tags=["agents"])


@router.get("", response_model=AgentConsoleRead)
async def get_console(db: Db, auth: Manager) -> AgentConsoleRead:
    """Return the health of the platform, each agent and recent runs."""
    return await agent_console.get_console(db, team_id=auth.team_id)


@router.get("/events", response_model=list[AgentEventRead])
async def get_events(db: Db, auth: Manager) -> list[AgentEventRead]:
    """Return recent agent, approval and delivery activity."""
    return await agent_console.list_agent_events(db, team_id=auth.team_id)


@router.get("/jobs")
async def get_jobs(auth: Manager) -> dict[str, Any]:
    """Return the team's background jobs."""
    return await list_team_jobs(auth.team_id)


@router.get("/runs/{run_id}", response_model=AgentRunRead)
async def get_run(run_id: UUID, db: Db, auth: Manager) -> AgentRun:
    """Return one run with its steps."""
    return await get_agent_run_or_404(db, run_id, team_id=auth.team_id)


@router.post("/{agent_name}/run", status_code=status.HTTP_202_ACCEPTED)
async def post_run(agent_name: str, auth: Manager) -> dict[str, Any]:
    """Run an agent over the whole team's data, or `pipeline_review` for the daily review."""
    if agent_name not in (*AGENT_NAMES, PIPELINE_REVIEW):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Unknown agent.")
    return await dispatch_job(
        "workflow_job", team_id=str(auth.team_id), workflow=agent_name, trigger="manual", actor_id=auth.user_id
    )
