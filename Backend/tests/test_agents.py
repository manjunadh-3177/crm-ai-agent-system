"""Rules used by the agents. No database or model is involved."""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from app.ai.agents.deal_coach import assess_deal
from app.ai.agents.lead_intelligence import score_contact
from app.ai.llm import parse_model_json
from app.schemas.ai import LeadSummaryResponse
from app.services.assistant import detect_intent

NOW = datetime(2026, 3, 10, 12, tzinfo=UTC)


def _contact(**overrides):
    fields = {"email": None, "phone": None, "account_id": None, "job_title": None, "description": None}
    return SimpleNamespace(**{**fields, **overrides})


@pytest.mark.parametrize(
    ("fields", "score", "tier"),
    [
        ({}, 0, "Cold"),
        ({"email": "a@example.com"}, 30, "Cold"),
        ({"email": "a@example.com", "phone": "+14155550100"}, 50, "Warm"),
        ({"email": "a@example.com", "phone": "+14155550100", "account_id": "x", "job_title": "CEO"}, 85, "Hot"),
    ],
)
def test_lead_score_and_tier(fields, score, tier) -> None:
    assert score_contact(_contact(**fields))[:2] == (score, tier)


def test_lead_reason_lists_only_what_matched() -> None:
    reason = score_contact(_contact(email="a@example.com"))[2]
    assert reason == "Email provided (+30)"


def _deal(*, idle_days: int = 0, closes_in: int | None = None, amount: str = "1000"):
    return SimpleNamespace(
        name="Pilot",
        amount=Decimal(amount),
        currency="USD",
        last_activity_at=NOW - timedelta(days=idle_days),
        expected_close_date=NOW.date() + timedelta(days=closes_in) if closes_in is not None else None,
    )


@pytest.mark.parametrize(
    ("deal", "health", "action"),
    [
        (_deal(), "healthy", None),
        (_deal(idle_days=8), "at_risk", None),
        (_deal(idle_days=8, amount="60000"), "at_risk", "high_value_idle"),
        (_deal(idle_days=20), "stalled", "stalled"),
        (_deal(closes_in=3), "healthy", "closing_soon"),
        (_deal(closes_in=-1), "at_risk", "close_date_passed"),
    ],
)
def test_deal_health_and_next_action(deal, health, action) -> None:
    assessment = assess_deal(deal, now=NOW)
    assert assessment.health == health
    assert (assessment.next_action.key if assessment.next_action else None) == action


def test_model_json_is_found_inside_prose_and_validated() -> None:
    raw = 'Sure!\n```json\n{"summary": "S", "recommended_next_action": "Call", "priority": "HIGH"}\n```'
    assert parse_model_json(raw, LeadSummaryResponse).priority == "high"
    with pytest.raises(ValueError):
        parse_model_json('{"summary": "S"}', LeadSummaryResponse)


@pytest.mark.parametrize(
    ("message", "intent"),
    [
        ("Which deals are stalled?", "stalled_deals"),
        ("How is the pipeline?", "pipeline_summary"),
        ("Draft an email to Ada Lovelace", "draft_followup"),
        ("Show pending approvals", "pending_approvals"),
        ("What did Ada say?", None),
    ],
)
def test_assistant_intents(message, intent) -> None:
    assert detect_intent(message) == intent


def test_periods() -> None:
    from app.services.analytics import period_dates

    today = date(2026, 2, 10)
    assert period_dates("last_quarter", today=today) == (date(2025, 10, 1), date(2025, 12, 31))
    assert period_dates("this_month", today=today) == (date(2026, 2, 1), today)
    assert period_dates("last_7_days", today=today) == (date(2026, 2, 4), today)
