"""Deal service layer."""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.agents.deal_coach import assess_deal
from app.events import emit_event
from app.jobs import dispatch_job
from app.models import Contact, Deal, DealContactRole, DealLineItem, DealStage, Product
from app.schemas.crm import (
    BulkDealStageUpdateRequest,
    BulkOperationResponse,
    DealContactRoleCreate,
    DealContactRoleUpdate,
    DealCreate,
    DealLineItemCreate,
    DealLineItemUpdate,
    DealStageUpdate,
    DealUpdate,
)
from app.services.audit import log_audit
from app.services.automations import run_trigger
from app.services.lookups import require_in_team, require_links_in_team

DECIMAL_ZERO = Decimal("0.00")


def _detail_query() -> Select[Deal]:
    return select(Deal).options(
        selectinload(Deal.stage),
        selectinload(Deal.owner),
        selectinload(Deal.contact),
        selectinload(Deal.account),
        selectinload(Deal.team),
        selectinload(Deal.line_items).selectinload(DealLineItem.product),
        selectinload(Deal.stakeholders).selectinload(DealContactRole.contact),
    )


async def list_deals(db: AsyncSession, *, team_id: UUID) -> list[Deal]:
    """Return all deals with the related records the UI shows."""
    result = await db.execute(_detail_query().where(Deal.team_id == team_id).order_by(Deal.created_at))
    return list(result.scalars())


async def get_deal_or_404(db: AsyncSession, deal_id: UUID, *, team_id: UUID, lock: bool = False) -> Deal:
    """Return the record with its related records, freshly loaded.

    Lock it before changing it, so that two changes at the same moment do not undo each other.
    """
    query = (
        _detail_query()
        .where(Deal.id == deal_id, Deal.team_id == team_id)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update(of=Deal)
    deal = await db.scalar(query)
    if deal is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Deal not found.")
    return deal


async def create_deal(
    db: AsyncSession,
    payload: DealCreate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Deal:
    """Create a deal, then start automations and the deal workflow."""
    stage = await require_in_team(db, DealStage, payload.stage_id, team_id=team_id)
    await require_links_in_team(
        db,
        team_id=team_id,
        contact_id=payload.contact_id,
        account_id=payload.account_id,
        user_id=payload.owner_user_id,
    )
    now = datetime.now(UTC)
    deal = Deal(team_id=team_id, last_activity_at=now, **payload.model_dump())
    if stage.is_closed:
        _close(deal, stage, now)
    db.add(deal)
    await db.flush()
    await _audit(db, deal, "deal.created", actor_id=actor_id, stage=stage.name)
    await db.commit()

    await emit_event("deal.created", {"deal_id": str(deal.id), "team_id": str(team_id)})
    await run_trigger(team_id, "deal.created", _trigger_payload(deal, stage))
    await _start_workflow(deal, "deal.created", actor_id)
    return await get_deal_or_404(db, deal.id, team_id=team_id)


async def update_deal(
    db: AsyncSession,
    deal_id: UUID,
    payload: DealUpdate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Deal:
    """Change a deal. Moving it to another stage here has the same effects as ``update_deal_stage``."""
    deal = await get_deal_or_404(db, deal_id, team_id=team_id, lock=True)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("contact_id", deal.contact_id) is None and changes.get("account_id", deal.account_id) is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Link the deal to a contact, an account, or both.",
        )
    if "currency" in changes and changes["currency"] != deal.currency and deal.line_items:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Remove the line items before changing the currency.",
        )
    await require_links_in_team(
        db,
        team_id=team_id,
        contact_id=changes.get("contact_id"),
        account_id=changes.get("account_id"),
        user_id=changes.get("owner_user_id"),
    )
    new_stage_id = changes.pop("stage_id", deal.stage_id)
    for field, value in changes.items():
        setattr(deal, field, value)
    if changes:
        _touch(deal)
        await _audit(db, deal, "deal.updated", actor_id=actor_id, updated_fields=sorted(changes))

    stage = None
    if new_stage_id != deal.stage_id:
        stage = await require_in_team(db, DealStage, new_stage_id, team_id=team_id)
        await _move(db, deal, stage, actor_id=actor_id)
    await db.commit()
    if changes:
        await emit_event("deal.updated", {"deal_id": str(deal.id), "team_id": str(team_id)})
    if stage is not None:
        await _announce_move(deal, stage)
        await _start_workflow(deal, "deal.stage_changed", actor_id)
    return await get_deal_or_404(db, deal.id, team_id=team_id)


async def update_deal_stage(
    db: AsyncSession,
    deal_id: UUID,
    payload: DealStageUpdate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Deal:
    """Move a deal to another stage."""
    return await update_deal(
        db, deal_id, DealUpdate(stage_id=payload.stage_id), team_id=team_id, actor_id=actor_id
    )


async def bulk_update_deal_stage(
    db: AsyncSession,
    payload: BulkDealStageUpdateRequest,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> BulkOperationResponse:
    """Move many deals at once. Automations run, but no AI drafts are written for a bulk change."""
    stage = await require_in_team(db, DealStage, payload.stage_id, team_id=team_id)
    result = await db.execute(
        select(Deal)
        .options(selectinload(Deal.stage))
        .where(Deal.team_id == team_id, Deal.id.in_(payload.ids), Deal.stage_id != stage.id)
        .order_by(Deal.id)
        .with_for_update(of=Deal)
    )
    deals = list(result.scalars())
    for deal in deals:
        await _move(db, deal, stage, actor_id=actor_id)
    await db.commit()
    for deal in deals:
        await _announce_move(deal, stage)
    return BulkOperationResponse(processed=len(deals), skipped=len(set(payload.ids)) - len(deals))


async def delete_deal(db: AsyncSession, deal_id: UUID, *, team_id: UUID, actor_id: str | None = None) -> None:
    """Delete a deal with its line items and stakeholders."""
    deal = await get_deal_or_404(db, deal_id, team_id=team_id, lock=True)
    await _audit(db, deal, "deal.deleted", actor_id=actor_id, name=deal.name)
    await db.delete(deal)
    await db.commit()
    await emit_event("deal.deleted", {"deal_id": str(deal_id), "team_id": str(team_id)})


async def _move(db: AsyncSession, deal: Deal, stage: DealStage, *, actor_id: str | None) -> None:
    previous = deal.stage.name
    now = datetime.now(UTC)
    deal.stage_id = stage.id
    deal.last_activity_at = now
    if stage.is_closed:
        _close(deal, stage, now)
    else:
        if deal.closed_at is not None:
            deal.probability = None  # 0% or 100% no longer applies to a reopened deal.
        deal.closed_at = None
        _touch(deal)
    await _audit(db, deal, "deal.stage_changed", actor_id=actor_id, from_stage=previous, to_stage=stage.name)


def _close(deal: Deal, stage: DealStage, now: datetime) -> None:
    deal.closed_at = now
    deal.probability = 100 if stage.name.lower() == "won" else 0
    deal.deal_health = "healthy"
    deal.deal_reason = f"Closed: {stage.name}."


def _touch(deal: Deal) -> None:
    """A person worked on the deal, so it is active and its health may have changed."""
    deal.last_activity_at = datetime.now(UTC)
    if deal.closed_at is None:
        assessment = assess_deal(deal)
        deal.deal_health = assessment.health
        deal.deal_reason = assessment.reason


async def _announce_move(deal: Deal, stage: DealStage) -> None:
    await emit_event(
        "deal.stage_changed",
        {"deal_id": str(deal.id), "team_id": str(deal.team_id), "to_stage_id": str(stage.id)},
    )
    await run_trigger(deal.team_id, "deal.stage_changed", _trigger_payload(deal, stage))


async def _start_workflow(deal: Deal, trigger: str, actor_id: str | None) -> None:
    await dispatch_job(
        "workflow_job",
        team_id=str(deal.team_id),
        workflow="deal_progress",
        trigger=trigger,
        entity_id=str(deal.id),
        actor_id=actor_id,
    )


def _trigger_payload(deal: Deal, stage: DealStage) -> dict[str, Any]:
    return {
        "id": str(deal.id),
        "amount": float(deal.amount or 0),
        "stage": stage.name,
        "deal_health": deal.deal_health,
        "contact_id": str(deal.contact_id) if deal.contact_id else None,
        "account_id": str(deal.account_id) if deal.account_id else None,
    }


async def _audit(
    db: AsyncSession, deal: Deal, action: str, *, actor_id: str | None = None, **metadata: Any
) -> None:
    await log_audit(
        db,
        action=action,
        entity_type="deal",
        entity_id=str(deal.id),
        actor_type="system" if actor_id == "automation" else "user",
        actor_id=actor_id,
        team_id=deal.team_id,
        metadata=metadata,
    )


async def add_deal_line_item(
    db: AsyncSession,
    deal_id: UUID,
    payload: DealLineItemCreate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Deal:
    """Attach a product to a deal."""
    deal = await get_deal_or_404(db, deal_id, team_id=team_id, lock=True)
    product = await require_in_team(db, Product, payload.product_id, team_id=team_id)
    unit_price = payload.unit_price if payload.unit_price is not None else product.price
    currency = product.currency
    if currency != deal.currency:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Product currency must match the deal currency.",
        )

    line_item = DealLineItem(
        team_id=team_id,
        deal_id=deal.id,
        product_id=product.id,
        quantity=_quantize(payload.quantity),
        unit_price=_quantize(unit_price),
        subtotal=_quantize(payload.quantity * unit_price),
        currency=currency,
    )
    previous_sum = _current_line_item_sum(deal.line_items)
    deal.line_items.append(line_item)
    await db.flush()
    _recalculate_deal_amount(deal, previous_sum=previous_sum)
    _touch(deal)
    await log_audit(
        db,
        action="deal.line_item.created",
        entity_type="deal_line_item",
        entity_id=str(line_item.id),
        actor_type="user",
        team_id=team_id,
        actor_id=actor_id,
        metadata={
            "deal_id": str(deal.id),
            "product_id": str(product.id),
            "quantity": str(line_item.quantity),
            "unit_price": str(line_item.unit_price),
            "subtotal": str(line_item.subtotal),
        },
    )
    await db.commit()
    return await get_deal_or_404(db, deal.id, team_id=team_id)


async def update_deal_line_item(
    db: AsyncSession,
    deal_id: UUID,
    line_item_id: UUID,
    payload: DealLineItemUpdate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Deal:
    """Update quantity or price on a deal line item."""
    deal = await get_deal_or_404(db, deal_id, team_id=team_id, lock=True)
    line_item = next((item for item in deal.line_items if item.id == line_item_id), None)
    if line_item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Line item not found.")

    previous_sum = _current_line_item_sum(deal.line_items)
    data = payload.model_dump(exclude_unset=True)
    if "quantity" in data and data["quantity"] is not None:
        line_item.quantity = _quantize(data["quantity"])
    if "unit_price" in data and data["unit_price"] is not None:
        line_item.unit_price = _quantize(data["unit_price"])
    line_item.subtotal = _quantize(line_item.quantity * line_item.unit_price)
    _recalculate_deal_amount(deal, previous_sum=previous_sum)
    _touch(deal)
    await log_audit(
        db,
        action="deal.line_item.updated",
        entity_type="deal_line_item",
        entity_id=str(line_item.id),
        actor_type="user",
        team_id=team_id,
        actor_id=actor_id,
        metadata={
            "deal_id": str(deal.id),
            "updated_fields": sorted(data.keys()),
            "subtotal": str(line_item.subtotal),
        },
    )
    await db.commit()
    return await get_deal_or_404(db, deal.id, team_id=team_id)


async def remove_deal_line_item(
    db: AsyncSession,
    deal_id: UUID,
    line_item_id: UUID,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Deal:
    """Remove a product from a deal."""
    deal = await get_deal_or_404(db, deal_id, team_id=team_id, lock=True)
    line_item = next((item for item in deal.line_items if item.id == line_item_id), None)
    if line_item is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Line item not found.")

    previous_sum = _current_line_item_sum(deal.line_items)
    line_item_id_str = str(line_item.id)
    await log_audit(
        db,
        action="deal.line_item.deleted",
        entity_type="deal_line_item",
        entity_id=line_item_id_str,
        actor_type="user",
        team_id=team_id,
        actor_id=actor_id,
        metadata={"deal_id": str(deal.id), "product_id": str(line_item.product_id)},
    )
    deal.line_items.remove(line_item)  # delete-orphan removes the row
    _recalculate_deal_amount(deal, previous_sum=previous_sum)
    _touch(deal)
    await db.commit()
    return await get_deal_or_404(db, deal.id, team_id=team_id)


async def list_deal_stakeholders(
    db: AsyncSession,
    deal_id: UUID,
    *,
    team_id: UUID,
) -> list[DealContactRole]:
    """Return stakeholders for a deal newest first."""
    deal = await get_deal_or_404(db, deal_id, team_id=team_id)
    result = await db.execute(
        select(DealContactRole)
        .options(selectinload(DealContactRole.contact))
        .where(DealContactRole.team_id == team_id, DealContactRole.deal_id == deal.id)
        .order_by(DealContactRole.created_at.desc())
    )
    return list(result.scalars().all())


async def create_deal_stakeholder(
    db: AsyncSession,
    deal_id: UUID,
    payload: DealContactRoleCreate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> DealContactRole:
    """Attach a contact to an account-linked deal as a stakeholder."""
    deal = await get_deal_or_404(db, deal_id, team_id=team_id, lock=True)
    await _validate_deal_stakeholder_payload(db, deal, payload.contact_id, team_id=team_id)

    existing = await _get_stakeholder_by_contact(db, deal_id=deal.id, contact_id=payload.contact_id, team_id=team_id)
    if existing is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This contact is already a stakeholder on the deal. Update the role instead.",
        )

    stakeholder = DealContactRole(
        team_id=team_id,
        deal_id=deal.id,
        contact_id=payload.contact_id,
        role=payload.role,
    )
    db.add(stakeholder)
    await db.flush()
    await log_audit(
        db,
        action="stakeholder.created",
        entity_type="deal_contact_role",
        entity_id=str(stakeholder.id),
        actor_type="user",
        team_id=team_id,
        actor_id=actor_id,
        metadata={
            "deal_id": str(deal.id),
            "contact_id": str(payload.contact_id),
            "role": payload.role,
        },
    )
    await db.commit()
    return await _get_stakeholder_or_404(db, stakeholder.id, deal_id=deal.id, team_id=team_id)


async def update_deal_stakeholder(
    db: AsyncSession,
    deal_id: UUID,
    stakeholder_id: UUID,
    payload: DealContactRoleUpdate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> DealContactRole:
    """Update a stakeholder role on a deal."""
    stakeholder = await _get_stakeholder_or_404(db, stakeholder_id, deal_id=deal_id, team_id=team_id)
    stakeholder.role = payload.role
    await log_audit(
        db,
        action="stakeholder.updated",
        entity_type="deal_contact_role",
        entity_id=str(stakeholder.id),
        actor_type="user",
        team_id=team_id,
        actor_id=actor_id,
        metadata={
            "deal_id": str(deal_id),
            "contact_id": str(stakeholder.contact_id),
            "role": payload.role,
        },
    )
    await db.commit()
    return await _get_stakeholder_or_404(db, stakeholder.id, deal_id=deal_id, team_id=team_id)


async def delete_deal_stakeholder(
    db: AsyncSession,
    deal_id: UUID,
    stakeholder_id: UUID,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> None:
    """Remove a stakeholder from a deal."""
    stakeholder = await _get_stakeholder_or_404(db, stakeholder_id, deal_id=deal_id, team_id=team_id)
    await log_audit(
        db,
        action="stakeholder.deleted",
        entity_type="deal_contact_role",
        entity_id=str(stakeholder.id),
        actor_type="user",
        team_id=team_id,
        actor_id=actor_id,
        metadata={
            "deal_id": str(deal_id),
            "contact_id": str(stakeholder.contact_id),
            "role": stakeholder.role,
        },
    )
    await db.delete(stakeholder)
    await db.commit()


def _recalculate_deal_amount(deal: Deal, *, previous_sum: Decimal) -> None:
    """Keep deal amount aligned to line items unless a manual override already exists."""
    current_sum = _current_line_item_sum(deal.line_items)
    current_amount = _quantize(deal.amount) if deal.amount is not None else None
    auto_managed = current_amount is None or (previous_sum > DECIMAL_ZERO and current_amount == previous_sum)
    if auto_managed:
        deal.amount = current_sum if current_sum > DECIMAL_ZERO else None


def _current_line_item_sum(line_items: list[DealLineItem]) -> Decimal:
    return sum((_quantize(item.subtotal) for item in line_items), start=DECIMAL_ZERO)


def _quantize(value: Decimal | float | int | None) -> Decimal:
    if value is None:
        return DECIMAL_ZERO
    return Decimal(str(value)).quantize(Decimal("0.01"))


async def _validate_deal_stakeholder_payload(
    db: AsyncSession,
    deal: Deal,
    contact_id: UUID,
    *,
    team_id: UUID,
) -> None:
    if deal.account_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Stakeholders are only available for account-linked deals.",
        )

    await require_in_team(db, Contact, contact_id, team_id=team_id)


async def _get_stakeholder_by_contact(
    db: AsyncSession,
    *,
    deal_id: UUID,
    contact_id: UUID,
    team_id: UUID,
) -> DealContactRole | None:
    result = await db.execute(
        select(DealContactRole).where(
            DealContactRole.team_id == team_id,
            DealContactRole.deal_id == deal_id,
            DealContactRole.contact_id == contact_id,
        )
    )
    return result.scalar_one_or_none()


async def _get_stakeholder_or_404(
    db: AsyncSession,
    stakeholder_id: UUID,
    *,
    deal_id: UUID,
    team_id: UUID,
) -> DealContactRole:
    result = await db.execute(
        select(DealContactRole)
        .options(selectinload(DealContactRole.contact))
        .where(
            DealContactRole.id == stakeholder_id,
            DealContactRole.team_id == team_id,
            DealContactRole.deal_id == deal_id,
        )
    )
    stakeholder = result.scalar_one_or_none()
    if stakeholder is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Stakeholder not found.",
        )
    return stakeholder
