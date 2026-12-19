"""Status of the agents, for the Agent Console."""

from __future__ import annotations

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents import COMPLIANCE, DEAL_COACH, LEAD_INTELLIGENCE, OUTREACH, PROPOSAL
from app.ai.llm import get_ai_health
from app.jobs import get_worker_health
from app.models import AgentRun, AuditLog, Team
from app.schemas.graphs import (
    AgentConsoleRead,
    AgentEventRead,
    AgentRunRead,
    AgentSnapshotRead,
    ConsoleHealthRead,
)
from app.services.agent_runs import list_agent_runs
from app.services.audit import describe_action
from app.services.scheduling import load_timezone

_DESCRIPTIONS = {
    LEAD_INTELLIGENCE: "Scores leads and summarizes what the CRM knows about them.",
    OUTREACH: "Writes introductions, follow-ups and nurture emails for approval.",
    DEAL_COACH: "Watches deal health and recommends the next best action.",
    PROPOSAL: "Writes a proposal when a deal reaches the Proposal stage.",
    COMPLIANCE: "Checks consent, content and opt-out rules before anything is sent.",
}
_EVENT_PREFIXES = ("agent.", "approval.", "compliance.", "email.", "sms.", "proposal.", "import.")
_RECENT = timedelta(days=1)


async def get_console(db: AsyncSession, *, team_id: UUID) -> AgentConsoleRead:
    """Return health, one card per agent, and recent runs."""
    runs = await list_agent_runs(db, team_id=team_id, limit=200)
    team = await db.get_one(Team, team_id)
    now = datetime.now(load_timezone(team.timezone))
    worker = await get_worker_health()
    ai = get_ai_health()
    return AgentConsoleRead(
        generated_at=now,
        health=ConsoleHealthRead(
            redis=worker["redis"],
            workers=worker["workers"],
            running_count=worker["running_count"],
            ai=ai.get("status", "unknown"),
            provider=ai.get("provider"),
            model=ai.get("model"),
        ),
        agents=[_snapshot(name, description, runs, now) for name, description in _DESCRIPTIONS.items()],
        runs=[AgentRunRead.model_validate(run) for run in runs[:30]],
    )


def _snapshot(name: str, description: str, runs: list[AgentRun], now: datetime) -> AgentSnapshotRead:
    """Summarize the runs an agent took part in, newest first."""
    own = [run for run in runs if run.graph_name == name or any(step["agent"] == name for step in run.steps)]
    latest = own[0] if own else None
    if latest is None or latest.created_at < now - _RECENT:
        status = "idle"
    elif latest.status == "running":
        status = "running"
    else:
        status = "error" if latest.status == "failed" else "success"
    messages = [step["message"] for step in latest.steps if step["agent"] == name] if latest else []
    return AgentSnapshotRead(
        name=name,
        description=description,
        status=status,
        last_run_at=latest.created_at if latest else None,
        last_message=messages[-1] if messages else (latest.result if latest else None),
        runs_today=sum(run.created_at.astimezone(now.tzinfo).date() == now.date() for run in own),
        completed_count=sum(run.status in {"completed", "awaiting_approval"} for run in own),
        failed_count=sum(run.status == "failed" for run in own),
    )


async def list_agent_events(db: AsyncSession, *, team_id: UUID, limit: int = 30) -> list[AgentEventRead]:
    """Return recent agent, approval and delivery activity."""
    logs = await db.scalars(
        select(AuditLog)
        .where(AuditLog.team_id == team_id, or_(*(AuditLog.action.startswith(prefix) for prefix in _EVENT_PREFIXES)))
        .order_by(AuditLog.created_at.desc())
        .limit(limit)
    )
    return [
        AgentEventRead(
            id=log.id,
            type=log.action,
            message=describe_action(log),
            level="error" if log.action.endswith((".failed", ".blocked")) else "info",
            created_at=log.created_at,
        )
        for log in logs
    ]
