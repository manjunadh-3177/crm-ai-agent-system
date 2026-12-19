"""Schemas for agent workflow runs."""

from datetime import datetime
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class AgentRunStepRead(BaseModel):
    time: datetime
    agent: str
    message: str


class AgentRunRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    graph_name: str
    event_name: str
    contact_id: UUID | None
    deal_id: UUID | None
    approval_id: UUID | None
    status: str
    result: str
    error: str | None
    records_affected: int
    steps: list[AgentRunStepRead]
    duration_ms: int
    created_at: datetime


class ConsoleHealthRead(BaseModel):
    redis: str
    workers: str
    running_count: int
    ai: str
    provider: str | None
    model: str | None


class AgentSnapshotRead(BaseModel):
    name: str
    description: str
    status: Literal["idle", "running", "success", "error"]
    last_run_at: datetime | None
    last_message: str | None
    runs_today: int
    completed_count: int
    failed_count: int


class AgentConsoleRead(BaseModel):
    generated_at: datetime
    health: ConsoleHealthRead
    agents: list[AgentSnapshotRead]
    runs: list[AgentRunRead]


class AgentEventRead(BaseModel):
    id: UUID
    type: str
    message: str
    level: Literal["info", "error"]
    created_at: datetime
