"""Account service layer."""

from __future__ import annotations

from decimal import Decimal
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.models import Account, Contact, Deal, DealContactRole
from app.schemas.crm import (
    AccountActivitySummaryRead,
    AccountCreate,
    AccountDetailClosedDealRead,
    AccountDetailContactRead,
    AccountDetailOpenDealRead,
    AccountDetailRead,
    AccountDetailStakeholderRead,
    AccountUpdate,
)
from app.services.audit import log_audit
from app.services.lookups import require_in_team


async def list_accounts(db: AsyncSession, *, team_id: UUID) -> list[Account]:
    """Return all accounts."""
    result = await db.execute(select(Account).where(Account.team_id == team_id).order_by(Account.created_at))
    return list(result.scalars())


async def get_account_detail(db: AsyncSession, account_id: UUID, *, team_id: UUID) -> AccountDetailRead:
    """Return an account with its people, deals and totals."""
    account = await require_in_team(db, Account, account_id, team_id=team_id)
    deals = list(
        await db.scalars(
            select(Deal)
            .options(
                selectinload(Deal.stage),
                selectinload(Deal.contact),
                selectinload(Deal.stakeholders).selectinload(DealContactRole.contact),
            )
            .where(Deal.team_id == team_id, Deal.account_id == account_id)
            .order_by(Deal.last_activity_at.desc())
        )
    )
    linked = await db.scalars(select(Contact).where(Contact.team_id == team_id, Contact.account_id == account_id))
    people = {contact.id: contact for contact in linked}
    for deal in deals:
        for contact in (deal.contact, *(stakeholder.contact for stakeholder in deal.stakeholders)):
            if contact is not None:
                people.setdefault(contact.id, contact)

    open_deals = [deal for deal in deals if not deal.stage.is_closed]
    closed_deals = [deal for deal in deals if deal.stage.is_closed]
    won_deals = [deal for deal in closed_deals if deal.stage.name.lower() == "won"]
    return AccountDetailRead(
        id=account.id,
        name=account.name,
        website=account.domain,
        industry=account.industry,
        created_at=account.created_at,
        contacts=[
            AccountDetailContactRead(
                id=contact.id,
                first_name=contact.first_name,
                last_name=contact.last_name,
                email=contact.email,
                phone=contact.phone,
            )
            for contact in sorted(people.values(), key=lambda item: item.full_name.lower())
        ],
        open_deals=[
            AccountDetailOpenDealRead(
                id=deal.id,
                name=deal.name,
                amount=deal.amount,
                stage=deal.stage.name,
                probability=deal.probability,
                expected_close_date=deal.expected_close_date,
            )
            for deal in open_deals
        ],
        closed_deals=[
            AccountDetailClosedDealRead(
                id=deal.id, name=deal.name, amount=deal.amount, stage=deal.stage.name, closed_at=deal.closed_at
            )
            for deal in closed_deals
        ],
        stakeholders=[
            AccountDetailStakeholderRead(
                deal_name=deal.name, contact_name=stakeholder.contact.full_name, role=stakeholder.role
            )
            for deal in deals
            for stakeholder in deal.stakeholders
        ],
        activity_summary=AccountActivitySummaryRead(
            total_contacts=len(people),
            total_open_deals=len(open_deals),
            pipeline_value=_total(open_deals),
            won_value=_total(won_deals),
            last_activity_at=max((deal.last_activity_at for deal in deals), default=None),
        ),
    )


async def create_account(
    db: AsyncSession, payload: AccountCreate, *, team_id: UUID, actor_id: str | None = None
) -> Account:
    """Create an account."""
    account = Account(team_id=team_id, **payload.model_dump())
    db.add(account)
    await db.flush()
    await _audit(db, account, "account.created", actor_id=actor_id)
    await db.commit()
    return account


async def update_account(
    db: AsyncSession, account_id: UUID, payload: AccountUpdate, *, team_id: UUID, actor_id: str | None = None
) -> Account:
    """Change an account."""
    account = await require_in_team(db, Account, account_id, team_id=team_id)
    changes = payload.model_dump(exclude_unset=True)
    for field, value in changes.items():
        setattr(account, field, value)
    await _audit(db, account, "account.updated", actor_id=actor_id, updated_fields=sorted(changes))
    await db.commit()
    return account


async def delete_account(db: AsyncSession, account_id: UUID, *, team_id: UUID, actor_id: str | None = None) -> None:
    """Delete an account. Its contacts stay, without the link."""
    account = await require_in_team(db, Account, account_id, team_id=team_id)
    only_party = await db.scalar(
        select(Deal.id)
        .where(Deal.team_id == team_id, Deal.account_id == account_id, Deal.contact_id.is_(None))
        .limit(1)
    )
    if only_party is not None:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="This account is the only party on a deal. Delete the deal or link it to a contact first.",
        )
    await _audit(db, account, "account.deleted", actor_id=actor_id)
    await db.delete(account)
    await db.commit()


def _total(deals: list[Deal]) -> Decimal:
    return sum((deal.amount for deal in deals if deal.amount is not None), start=Decimal("0.00"))


async def _audit(
    db: AsyncSession, account: Account, action: str, *, actor_id: str | None = None, **metadata: Any
) -> None:
    await log_audit(
        db,
        action=action,
        entity_type="account",
        entity_id=str(account.id),
        actor_type="user",
        actor_id=actor_id,
        team_id=account.team_id,
        metadata={"name": account.name, **metadata},
    )
