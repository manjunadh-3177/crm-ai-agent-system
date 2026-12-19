"""Deal routes."""

from uuid import UUID

from fastapi import APIRouter, status

from app.models import Deal, DealContactRole, Document
from app.routers.deps import CurrentUser, Db
from app.schemas.crm import (
    BulkDealStageUpdateRequest,
    BulkOperationResponse,
    DealContactRoleCreate,
    DealContactRoleRead,
    DealContactRoleUpdate,
    DealCreate,
    DealLineItemCreate,
    DealLineItemUpdate,
    DealStageUpdate,
    DealSummaryRead,
    DealTimelineItem,
    DealUpdate,
    DocumentRead,
)
from app.services import deals, proposals
from app.services.audit import list_deal_timeline

router = APIRouter(prefix="/deals", tags=["deals"])


@router.get("", response_model=list[DealSummaryRead])
async def get_deals(db: Db, auth: CurrentUser) -> list[Deal]:
    """Return all deals."""
    return await deals.list_deals(db, team_id=auth.team_id)


@router.post("", response_model=DealSummaryRead, status_code=status.HTTP_201_CREATED)
async def post_deal(payload: DealCreate, db: Db, auth: CurrentUser) -> Deal:
    """Create a deal."""
    return await deals.create_deal(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/bulk-stage", response_model=BulkOperationResponse)
async def post_bulk_stage(payload: BulkDealStageUpdateRequest, db: Db, auth: CurrentUser) -> BulkOperationResponse:
    """Move several deals to one stage."""
    return await deals.bulk_update_deal_stage(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.get("/{deal_id}", response_model=DealSummaryRead)
async def get_deal(deal_id: UUID, db: Db, auth: CurrentUser) -> Deal:
    """Return one deal."""
    return await deals.get_deal_or_404(db, deal_id, team_id=auth.team_id)


@router.patch("/{deal_id}", response_model=DealSummaryRead)
async def patch_deal(deal_id: UUID, payload: DealUpdate, db: Db, auth: CurrentUser) -> Deal:
    """Change a deal."""
    return await deals.update_deal(db, deal_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.delete("/{deal_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_deal(deal_id: UUID, db: Db, auth: CurrentUser) -> None:
    """Delete a deal."""
    await deals.delete_deal(db, deal_id, team_id=auth.team_id, actor_id=auth.user_id)


@router.patch("/{deal_id}/stage", response_model=DealSummaryRead)
async def patch_deal_stage(deal_id: UUID, payload: DealStageUpdate, db: Db, auth: CurrentUser) -> Deal:
    """Move a deal to another stage."""
    return await deals.update_deal_stage(db, deal_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.get("/{deal_id}/timeline", response_model=list[DealTimelineItem])
async def get_deal_timeline(deal_id: UUID, db: Db, auth: CurrentUser) -> list[DealTimelineItem]:
    """Return what happened on a deal."""
    await deals.get_deal_or_404(db, deal_id, team_id=auth.team_id)
    return await list_deal_timeline(db, deal_id, team_id=auth.team_id)


# --- Line items ---------------------------------------------------------------


@router.post("/{deal_id}/line-items", response_model=DealSummaryRead, status_code=status.HTTP_201_CREATED)
async def post_line_item(deal_id: UUID, payload: DealLineItemCreate, db: Db, auth: CurrentUser) -> Deal:
    """Add a product to a deal."""
    return await deals.add_deal_line_item(db, deal_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.patch("/{deal_id}/line-items/{line_item_id}", response_model=DealSummaryRead)
async def patch_line_item(
    deal_id: UUID, line_item_id: UUID, payload: DealLineItemUpdate, db: Db, auth: CurrentUser
) -> Deal:
    """Change the quantity or price of a line item."""
    return await deals.update_deal_line_item(
        db, deal_id, line_item_id, payload, team_id=auth.team_id, actor_id=auth.user_id
    )


@router.delete("/{deal_id}/line-items/{line_item_id}", response_model=DealSummaryRead)
async def delete_line_item(deal_id: UUID, line_item_id: UUID, db: Db, auth: CurrentUser) -> Deal:
    """Remove a line item."""
    return await deals.remove_deal_line_item(
        db, deal_id, line_item_id, team_id=auth.team_id, actor_id=auth.user_id
    )


# --- Stakeholders -------------------------------------------------------------


@router.get("/{deal_id}/stakeholders", response_model=list[DealContactRoleRead])
async def get_stakeholders(deal_id: UUID, db: Db, auth: CurrentUser) -> list[DealContactRole]:
    """Return the people involved in a deal."""
    return await deals.list_deal_stakeholders(db, deal_id, team_id=auth.team_id)


@router.post("/{deal_id}/stakeholders", response_model=DealContactRoleRead, status_code=status.HTTP_201_CREATED)
async def post_stakeholder(
    deal_id: UUID, payload: DealContactRoleCreate, db: Db, auth: CurrentUser
) -> DealContactRole:
    """Add a stakeholder."""
    return await deals.create_deal_stakeholder(db, deal_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.patch("/{deal_id}/stakeholders/{stakeholder_id}", response_model=DealContactRoleRead)
async def patch_stakeholder(
    deal_id: UUID, stakeholder_id: UUID, payload: DealContactRoleUpdate, db: Db, auth: CurrentUser
) -> DealContactRole:
    """Change a stakeholder's role."""
    return await deals.update_deal_stakeholder(
        db, deal_id, stakeholder_id, payload, team_id=auth.team_id, actor_id=auth.user_id
    )


@router.delete("/{deal_id}/stakeholders/{stakeholder_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_stakeholder(deal_id: UUID, stakeholder_id: UUID, db: Db, auth: CurrentUser) -> None:
    """Remove a stakeholder."""
    await deals.delete_deal_stakeholder(
        db, deal_id, stakeholder_id, team_id=auth.team_id, actor_id=auth.user_id
    )


# --- Proposals ----------------------------------------------------------------


@router.get("/{deal_id}/proposals", response_model=list[DocumentRead])
async def get_proposals(deal_id: UUID, db: Db, auth: CurrentUser) -> list[Document]:
    """Return a deal's proposals, newest first."""
    return await proposals.list_proposals(db, deal_id=deal_id, team_id=auth.team_id)


@router.post("/{deal_id}/proposals", response_model=DocumentRead, status_code=status.HTTP_201_CREATED)
async def post_proposal(deal_id: UUID, db: Db, auth: CurrentUser) -> Document:
    """Write a new proposal draft."""
    return await proposals.generate_proposal(db, deal_id=deal_id, team_id=auth.team_id, actor_id=auth.user_id)
