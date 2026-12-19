"""Starter data for a workspace."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.agents.deal_coach import assess_deal
from app.ai.agents.lead_intelligence import score_contact
from app.ai.agents.outreach import template_draft
from app.models import (
    Account,
    AutomationRule,
    Contact,
    Deal,
    DealContactRole,
    DealLineItem,
    DealStage,
    Meeting,
    Note,
    Product,
    Task,
    Team,
    User,
)
from app.services.approvals import request_approval
from app.services.audit import log_audit
from app.services.consent import record_consent

DEFAULT_STAGES = (
    ("Lead", False),
    ("Qualified", False),
    ("Proposal", False),
    ("Negotiation", False),
    ("Won", True),
    ("Lost", True),
)

_ACCOUNTS = (
    ("Northstar Logistics", "northstar.example.com", "Logistics"),
    ("BrightPath Health", "brightpath.example.com", "Healthcare"),
    ("PeakWorks Manufacturing", "peakworks.example.com", "Manufacturing"),
    ("HarborLane Finance", "harborlane.example.com", "Financial services"),
)

# first name, last name, email, phone, job title, description, account index
_CONTACTS = (
    (
        "Ava",
        "Martinez",
        "ava.martinez@northstar.example.com",
        "+14155550101",
        "VP Operations",
        "Wants to cut empty miles across three regional depots.",
        0,
    ),
    ("Noah", "Patel", "noah.patel@brightpath.example.com", "+14155550102", "Director of IT", None, 1),
    (
        "Mia",
        "Johnson",
        "mia.johnson@peakworks.example.com",
        "+14155550103",
        "Head of Revenue",
        "Renewal sponsor. Prefers short emails with numbers.",
        2,
    ),
    ("Liam", "Chen", "liam.chen@harborlane.example.com", None, "Procurement Lead", None, 3),
    ("Emma", "Davis", "emma.davis@example.com", "+14155550105", None, "Independent consultant.", None),
    ("James", "Garcia", "james.garcia@example.org", None, None, None, None),
)

_PRODUCTS = (
    ("Platform subscription", "PLAT-12", "Twelve-month platform subscription", "12000.00"),
    ("Onboarding package", "ONB-01", "Guided setup, data migration and training", "4500.00"),
    ("Premium support", "SUP-12", "Priority support with a four-hour response time", "6000.00"),
    ("Analytics add-on", "ANL-12", "Custom dashboards and scheduled reports", "3500.00"),
)

# name, amount, probability, stage, account, contact, days until close, days since last activity
_DEALS = (
    ("Northstar Routing Expansion", "42000.00", 20, "Lead", 0, 0, 45, 2),
    ("BrightPath Patient Portal", "28500.00", 25, "Lead", 1, 1, 38, 9),
    ("PeakWorks Renewal", "36000.00", 45, "Qualified", 2, 2, 30, 1),
    ("HarborLane Risk Dashboard", "52000.00", 50, "Qualified", 3, 3, 42, 10),
    ("Davis Advisory Retainer", "4800.00", 65, "Proposal", None, 4, 18, 3),
    ("Northstar Fleet Analytics", "67000.00", 70, "Proposal", 0, 0, 21, 4),
    ("PeakWorks Plant Pilot", "24500.00", 80, "Negotiation", 2, 2, 5, 1),
    ("HarborLane Compliance Add-on", "31000.00", 75, "Negotiation", 3, 3, 12, 18),
    ("BrightPath Support Upgrade", "19500.00", 100, "Won", 1, 1, -2, 2),
    ("Garcia Starter Plan", "2200.00", 0, "Lost", None, 5, -3, 3),
)


async def seed_workspace(session: AsyncSession, *, team_id: UUID, owner: User) -> dict[str, DealStage]:
    """Create what every workspace needs. The caller commits."""
    existing = await session.scalars(select(DealStage).where(DealStage.team_id == team_id))
    stages = {stage.name: stage for stage in existing}
    for position, (name, is_closed) in enumerate(DEFAULT_STAGES, start=1):
        if name not in stages:
            stages[name] = DealStage(team_id=team_id, name=name, position=position, is_closed=is_closed)
            session.add(stages[name])
    await session.flush()
    await log_audit(
        session,
        action="team.created",
        entity_type="team",
        entity_id=str(team_id),
        actor_type="user",
        actor_id=str(owner.id),
        team_id=team_id,
    )
    return stages


async def has_crm_data(session: AsyncSession, *, team_id: UUID) -> bool:
    """Return whether the team already has records that sample data would mix with."""
    for model in (Contact, Account, Deal, Product):
        if await session.scalar(select(model.id).where(model.team_id == team_id).limit(1)) is not None:
            return True
    return False


async def seed_demo_data(session: AsyncSession, *, team: Team, owner: User) -> None:
    """Add fictional sample records to an empty workspace. The caller commits.

    Addresses use reserved example domains, so a demo can never reach a real person.
    """
    team_id = team.id
    now = datetime.now(UTC)
    stages = {
        stage.name: stage for stage in await session.scalars(select(DealStage).where(DealStage.team_id == team_id))
    }
    if not team.postal_address:
        team.postal_address = "100 Example Street, Springfield, USA"

    accounts = [
        Account(team_id=team_id, name=name, domain=domain, industry=industry) for name, domain, industry in _ACCOUNTS
    ]
    products = [
        Product(team_id=team_id, name=name, sku=sku, description=description, price=Decimal(price), custom_fields={})
        for name, sku, description, price in _PRODUCTS
    ]
    session.add_all([*accounts, *products])
    await session.flush()

    contacts = []
    for first, last, email, phone, job_title, description, account in _CONTACTS:
        contact = Contact(
            team_id=team_id,
            first_name=first,
            last_name=last,
            email=email,
            phone=phone,
            job_title=job_title,
            description=description,
            account_id=accounts[account].id if account is not None else None,
            preferred_timezone="America/New_York",
            working_days="Mon-Fri",
            working_hours_start="09:00",
            working_hours_end="17:00",
        )
        contact.lead_score, contact.lead_tier, contact.lead_reason = score_contact(contact)
        contacts.append(contact)
    session.add_all(contacts)
    await session.flush()
    for contact in contacts[:5]:
        await record_consent(session, contact, channel="email", granted=True, source="user", actor_id=str(owner.id))
        if contact.phone:
            await record_consent(session, contact, channel="sms", granted=True, source="user", actor_id=str(owner.id))

    deals: dict[str, Deal] = {}
    for name, amount, probability, stage_name, account_index, contact_index, close_in, idle in _DEALS:
        stage = stages[stage_name]
        deal = Deal(
            team_id=team_id,
            name=name,
            amount=Decimal(amount),
            currency="USD",
            probability=probability,
            expected_close_date=date.today() + timedelta(days=close_in),
            owner_user_id=owner.id,
            stage_id=stage.id,
            account_id=accounts[account_index].id if account_index is not None else None,
            contact_id=contacts[contact_index].id,
            created_at=now - timedelta(days=idle + 20),
            last_activity_at=now - timedelta(days=idle),
            closed_at=now - timedelta(days=idle) if stage.is_closed else None,
        )
        if stage.is_closed:
            deal.deal_health, deal.deal_reason = "healthy", f"Closed: {stage.name}."
        else:
            assessment = assess_deal(deal, now=now)
            deal.deal_health, deal.deal_reason = assessment.health, assessment.reason
        deals[name] = deal
    session.add_all(deals.values())
    await session.flush()

    pilot = deals["PeakWorks Plant Pilot"]
    analytics = deals["Northstar Fleet Analytics"]
    for product, quantity in ((products[0], 1), (products[1], 1), (products[2], 1)):
        session.add(
            DealLineItem(
                team_id=team_id,
                deal_id=analytics.id,
                product_id=product.id,
                quantity=Decimal(quantity),
                unit_price=product.price,
                subtotal=product.price * quantity,
                currency="USD",
            )
        )
    session.add_all(
        [
            DealContactRole(team_id=team_id, deal_id=analytics.id, contact_id=contacts[0].id, role="decision_maker"),
            Task(
                team_id=team_id,
                title="Confirm the pilot scope with Mia",
                description="Agree which lines are in the pilot and who signs it off.",
                due_at=now + timedelta(days=1),
                priority="high",
                status="open",
                assigned_user_id=str(owner.id),
                contact_id=contacts[2].id,
                deal_id=pilot.id,
                account_id=accounts[2].id,
            ),
            Task(
                team_id=team_id,
                title="Send HarborLane the security questionnaire",
                due_at=now + timedelta(days=3),
                priority="med",
                status="open",
                assigned_user_id=str(owner.id),
                contact_id=contacts[3].id,
                account_id=accounts[3].id,
            ),
            Meeting(
                team_id=team_id,
                title="Northstar proposal review",
                description="Walk through scope, pricing and rollout plan.",
                starts_at=_next_weekday(now),
                ends_at=_next_weekday(now) + timedelta(minutes=45),
                timezone=team.timezone,
                location="Video call",
                meeting_type="demo",
                status="scheduled",
                reminder_minutes=15,
                contact_id=contacts[0].id,
                deal_id=analytics.id,
                account_id=accounts[0].id,
            ),
            Note(
                team_id=team_id,
                body="Mia has budget approval for the pilot. The plant manager still needs to agree on dates.",
                entity_type="deal",
                entity_id=pilot.id,
                created_by_user_id=str(owner.id),
            ),
            AutomationRule(
                team_id=team_id,
                name="Plan next steps after a meeting",
                description="Creates a follow-up task when a meeting is completed.",
                trigger_type="meeting.completed",
                conditions_json={"type": "always"},
                action_type="create_task",
                action_payload_json={"title": "Send a recap and agree on next steps", "priority": "high"},
                is_enabled=True,
            ),
        ]
    )
    quiet = deals["HarborLane Compliance Add-on"]
    await request_approval(
        session,
        contact=contacts[3],
        team=team,
        draft=template_draft(intent="nurture", contact=contacts[3], team=team, deal=quiet),
        source="nurture",
        deal_id=quiet.id,
    )
    await log_audit(
        session,
        action="team.sample_data_added",
        entity_type="team",
        entity_id=str(team_id),
        actor_type="user",
        actor_id=str(owner.id),
        team_id=team_id,
    )


def _next_weekday(now: datetime) -> datetime:
    """Two days from now at 15:00 UTC, moved past the weekend."""
    day = now + timedelta(days=2)
    while day.weekday() >= 5:
        day += timedelta(days=1)
    return day.replace(hour=15, minute=0, second=0, microsecond=0)
