"""Schemas for AI gateway endpoints."""

from datetime import date, datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import AwareDatetime, BaseModel, Field, field_validator

from app.schemas.crm import Timezone


class LeadSummaryRequest(BaseModel):
    """Request body for the lead summary endpoint."""

    contact_id: UUID
    deal_id: UUID | None = None


class LeadSummaryResponse(BaseModel):
    """Normalized AI summary response."""

    summary: str
    recommended_next_action: str
    priority: Literal["low", "medium", "high"]

    @field_validator("priority", mode="before")
    @classmethod
    def normalize_priority(cls, value: object) -> object:
        return value.strip().lower() if isinstance(value, str) else value


class DraftEmailRequest(BaseModel):
    """Draft an email for a deal, or for a contact without a deal."""

    contact_id: UUID | None = None
    deal_id: UUID | None = None


class DraftContent(BaseModel):
    """Message text written by the OutreachAgent or a person."""

    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1)


class DraftEmailResponse(BaseModel):
    """A stored draft and the approval that guards it."""

    approval_id: UUID
    subject: str
    body: str
    warnings: list[str] = Field(default_factory=list)


class DraftEmailUpdateRequest(BaseModel):
    """Manual edits to an existing email draft."""

    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=20000)


class ContactMemoryResponse(BaseModel):
    """Structured memory summary for a contact."""

    relationship_status: str
    last_contacted_at: datetime | None = None
    common_topics: list[str]
    responsiveness: str
    recommended_tone: str


class ForecastStageMetric(BaseModel):
    """Count of deals in a given stage."""

    stage: str
    count: int


class ForecastDealItem(BaseModel):
    """Compact deal item used in analytics responses."""

    id: UUID
    name: str
    amount: float | None = None
    currency: str
    probability: int | None = None
    stage: str
    owner: str | None = None
    expected_close_date: date | None = None
    last_activity_at: datetime | None = None
    stalled_days: int | None = None


class ForecastWinLossMetric(BaseModel):
    """Count and value for won/lost period metrics."""

    count: int
    total_value: float


class ForecastMetricsResponse(BaseModel):
    """Deterministic team pipeline analytics."""

    deals_by_stage: list[ForecastStageMetric]
    total_pipeline_value: float
    weighted_pipeline_value: float
    avg_deal_size: float
    stalled_deals: list[ForecastDealItem]
    won_this_month: ForecastWinLossMetric
    lost_this_month: ForecastWinLossMetric
    close_this_month_estimate: float
    top_open_deals: list[ForecastDealItem]


class ForecastInsightResponse(BaseModel):
    """Forecast manager guidance for managers."""

    summary: str
    risks: list[str]
    opportunities: list[str]
    recommended_actions: list[str]


class ForecastInsightEnvelope(BaseModel):
    """Combined metrics plus manager-facing forecast commentary."""

    metrics: ForecastMetricsResponse
    summary: str
    risks: list[str]
    opportunities: list[str]
    recommended_actions: list[str]


class ApprovalDecisionRequest(BaseModel):
    """Decision on a draft. The channel applies only when approving."""

    notes: str | None = Field(default=None, max_length=1000)
    channel: Literal["email", "sms"] = "email"


class AgentApprovalListItem(BaseModel):
    """Approval queue item for the UI."""

    id: UUID
    type: Literal["email", "sms"]
    source: str
    status: Literal["pending", "approved", "rejected"]
    contact_id: UUID
    deal_id: UUID | None = None
    draft_id: UUID
    created_at: datetime
    decided_at: datetime | None = None
    decision_notes: str | None = None
    executed_at: datetime | None = None
    execution_status: str | None = None
    provider_message_id: str | None = None
    execution_detail: str | None = None
    contact_name: str
    subject: str
    body: str
    sms_body: str | None = None


class AgentApprovalDecisionResponse(BaseModel):
    """Approval decision result."""

    id: UUID
    status: Literal["pending", "approved", "rejected"]
    decided_at: datetime | None = None
    decision_notes: str | None = None
    executed_at: datetime | None = None
    execution_status: str | None = None
    provider_message_id: str | None = None
    execution_detail: str | None = None


class WorkflowOutcomeResponse(BaseModel):
    """Result of starting or running an agent workflow."""

    status: Literal["completed", "awaiting_approval", "failed"]
    approval_id: UUID | None = None
    message: str


class ResearchInsights(BaseModel):
    """What the LeadIntelligenceAgent infers from CRM data."""

    research_summary: str
    industry: str = "Unknown"
    company_size_guess: str = "unknown"
    outreach_angle: str
    confidence_score: int = Field(default=0, ge=0, le=100)


class SchedulerSuggestRequest(BaseModel):
    """Scheduler suggestion request."""

    contact_id: UUID | None = None
    deal_id: UUID | None = None
    duration_minutes: int = Field(default=30, ge=15, le=120)
    timezone: Timezone = "UTC"


class SchedulerSuggestedSlot(BaseModel):
    """Suggested slot for a meeting."""

    starts_at: datetime
    ends_at: datetime
    label: str
    your_time_label: str
    customer_time_label: str
    your_timezone: str
    customer_timezone: str
    duration_minutes: int


class SchedulerAvailabilitySummary(BaseModel):
    """Availability summary for one side of the scheduling match."""

    timezone: str
    working_days: str
    working_hours_start: str
    working_hours_end: str
    preferred_meeting_windows: str | None = None
    blocked_days: str | None = None
    summary: str


class SchedulerSuggestResponse(BaseModel):
    """Available slot suggestions."""

    slots: list[SchedulerSuggestedSlot]
    message: str
    your_availability: SchedulerAvailabilitySummary
    customer_availability: SchedulerAvailabilitySummary


class SchedulerBookRequest(BaseModel):
    """Scheduler booking request."""

    contact_id: UUID | None = None
    deal_id: UUID | None = None
    starts_at: AwareDatetime
    duration_minutes: int = Field(default=30, ge=15, le=120)
    timezone: Timezone = "UTC"


class AssistantRequest(BaseModel):
    """A question for the CRM assistant."""

    message: str = Field(min_length=1, max_length=2000)


class AssistantResponse(BaseModel):
    """The assistant's answer plus data for the UI."""

    intent: str
    answer: str
    data: dict[str, Any] = Field(default_factory=dict)
    suggested_actions: list[str] = Field(default_factory=list)
