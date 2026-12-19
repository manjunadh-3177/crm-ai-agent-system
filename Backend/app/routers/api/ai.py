"""AI features that a person starts from a record."""

from uuid import UUID

from fastapi import APIRouter, HTTPException, status

from app.ai.workflows import OUTREACH_DRAFT, run_workflow
from app.routers.deps import CurrentUser, Db, Manager
from app.schemas.ai import (
    AssistantRequest,
    AssistantResponse,
    DraftEmailRequest,
    ForecastInsightEnvelope,
    LeadSummaryRequest,
    LeadSummaryResponse,
    ResearchInsights,
    WorkflowOutcomeResponse,
)
from app.services import assistant, lead_context, research
from app.services.forecast import get_forecast

router = APIRouter(prefix="/ai", tags=["ai"])


@router.post("/assistant", response_model=AssistantResponse)
async def post_assistant(payload: AssistantRequest, db: Db, auth: CurrentUser) -> AssistantResponse:
    """Ask the CRM assistant a question."""
    return await assistant.answer(db, payload.message, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/lead-summary", response_model=LeadSummaryResponse)
async def post_lead_summary(payload: LeadSummaryRequest, db: Db, auth: CurrentUser) -> LeadSummaryResponse:
    """Summarize a contact and suggest the next action."""
    return await lead_context.summarize_lead(
        db, contact_id=payload.contact_id, deal_id=payload.deal_id, team_id=auth.team_id
    )


@router.post("/draft-email", response_model=WorkflowOutcomeResponse)
async def post_draft_email(payload: DraftEmailRequest, db: Db, auth: CurrentUser) -> WorkflowOutcomeResponse:
    """Write an email for a contact or deal and put it in the approval queue."""
    entity_id = payload.deal_id or payload.contact_id
    if entity_id is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Choose a contact or a deal.")
    outcome = await run_workflow(
        db, OUTREACH_DRAFT, team_id=auth.team_id, trigger="manual", entity_id=entity_id, actor_id=auth.user_id
    )
    return WorkflowOutcomeResponse(
        status=outcome["status"], approval_id=outcome["approval_id"], message=outcome["result"]
    )


@router.post("/research/contact/{contact_id}", response_model=ResearchInsights)
async def post_research_contact(contact_id: UUID, db: Db, auth: CurrentUser) -> ResearchInsights:
    """Refresh the research note on a contact."""
    return await research.research_contact(db, contact_id, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/research/account/{account_id}", response_model=ResearchInsights)
async def post_research_account(account_id: UUID, db: Db, auth: CurrentUser) -> ResearchInsights:
    """Refresh the research note on an account."""
    return await research.research_account(db, account_id, team_id=auth.team_id, actor_id=auth.user_id)


@router.get("/forecast", response_model=ForecastInsightEnvelope)
async def get_forecast_insights(db: Db, auth: Manager) -> ForecastInsightEnvelope:
    """Return pipeline metrics with commentary."""
    return await get_forecast(db, team_id=auth.team_id)
