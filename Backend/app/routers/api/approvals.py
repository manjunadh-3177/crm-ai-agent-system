"""Human review of AI-written messages."""

from uuid import UUID

from fastapi import APIRouter

from app.routers.deps import CurrentUser, Db
from app.schemas.ai import (
    AgentApprovalDecisionResponse,
    AgentApprovalListItem,
    ApprovalDecisionRequest,
    DraftEmailResponse,
    DraftEmailUpdateRequest,
)
from app.services import approvals

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("", response_model=list[AgentApprovalListItem])
async def get_pending(db: Db, auth: CurrentUser) -> list[AgentApprovalListItem]:
    """Return drafts waiting for a decision."""
    return await approvals.list_pending_approvals(db, team_id=auth.team_id)


@router.get("/history", response_model=list[AgentApprovalListItem])
async def get_history(db: Db, auth: CurrentUser) -> list[AgentApprovalListItem]:
    """Return past decisions and what happened to each message."""
    return await approvals.list_approval_history(db, team_id=auth.team_id)


@router.patch("/{approval_id}/draft", response_model=DraftEmailResponse)
async def patch_draft(
    approval_id: UUID, payload: DraftEmailUpdateRequest, db: Db, auth: CurrentUser
) -> DraftEmailResponse:
    """Edit a draft before deciding."""
    return await approvals.update_draft(
        db, approval_id=approval_id, team_id=auth.team_id, payload=payload, actor_id=auth.user_id
    )


@router.post("/{approval_id}/approve", response_model=AgentApprovalDecisionResponse)
async def post_approve(
    approval_id: UUID, db: Db, auth: CurrentUser, payload: ApprovalDecisionRequest | None = None
) -> AgentApprovalDecisionResponse:
    """Approve a draft for email or SMS and queue it for sending."""
    decision = payload or ApprovalDecisionRequest()
    return await approvals.approve(
        db,
        approval_id=approval_id,
        team_id=auth.team_id,
        actor_id=auth.user_id,
        notes=decision.notes,
        channel=decision.channel,
    )


@router.post("/{approval_id}/reject", response_model=AgentApprovalDecisionResponse)
async def post_reject(
    approval_id: UUID, db: Db, auth: CurrentUser, payload: ApprovalDecisionRequest | None = None
) -> AgentApprovalDecisionResponse:
    """Reject a draft. Nothing is sent."""
    return await approvals.reject(
        db,
        approval_id=approval_id,
        team_id=auth.team_id,
        actor_id=auth.user_id,
        notes=payload.notes if payload else None,
    )


@router.post("/{approval_id}/retry", response_model=AgentApprovalDecisionResponse)
async def post_retry(approval_id: UUID, db: Db, auth: CurrentUser) -> AgentApprovalDecisionResponse:
    """Try a failed delivery again."""
    return await approvals.retry_delivery(
        db, approval_id=approval_id, team_id=auth.team_id, actor_id=auth.user_id
    )


@router.post("/{approval_id}/cancel", response_model=AgentApprovalDecisionResponse)
async def post_cancel(approval_id: UUID, db: Db, auth: CurrentUser) -> AgentApprovalDecisionResponse:
    """Cancel a message that is still queued."""
    return await approvals.cancel_delivery(
        db, approval_id=approval_id, team_id=auth.team_id, actor_id=auth.user_id
    )
