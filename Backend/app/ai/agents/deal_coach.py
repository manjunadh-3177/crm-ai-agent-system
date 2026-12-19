"""DealCoachAgent: judges deal health and picks the next best action."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.models import Deal

AT_RISK_DAYS = 7
STALLED_DAYS = 14
CLOSE_SOON_DAYS = 7
HIGH_VALUE = Decimal(50_000)

Health = Literal["healthy", "at_risk", "stalled"]


@dataclass(frozen=True, slots=True)
class NextAction:
    """One recommended task. ``key`` identifies the signal, so it is not raised twice."""

    key: str
    title: str
    reason: str
    priority: Literal["med", "high"]


@dataclass(frozen=True, slots=True)
class Assessment:
    health: Health
    reason: str
    next_action: NextAction | None = None


def assess_deal(deal: Deal, *, now: datetime | None = None) -> Assessment:
    """Assess an open deal. The most urgent signal wins, so a deal never gets a pile of tasks."""
    now = now or datetime.now(UTC)
    idle_days = max((now - deal.last_activity_at).days, 0)
    days = f"{idle_days} day{'' if idle_days == 1 else 's'}"

    if idle_days >= STALLED_DAYS:
        health: Health = "stalled"
        reason = f"No activity for {days}."
    elif idle_days >= AT_RISK_DAYS:
        health = "at_risk"
        reason = f"No activity for {days}."
    else:
        health = "healthy"
        reason = "Active in the last week."

    action: NextAction | None = None
    days_to_close = (deal.expected_close_date - now.date()).days if deal.expected_close_date else None
    if days_to_close is not None and days_to_close < 0:
        health = "at_risk" if health == "healthy" else health
        reason = f"{reason} The expected close date has passed."
        action = NextAction(
            "close_date_passed",
            f"Update the close date: {deal.name}",
            f"The expected close date was {deal.expected_close_date}. Confirm the timeline with the buyer.",
            "high",
        )
    elif health == "stalled":
        action = NextAction(
            "stalled",
            f"Revive stalled deal: {deal.name}",
            f"{reason} Contact the buyer and confirm whether this is still a priority.",
            "high",
        )
    elif health == "at_risk" and (deal.amount or 0) >= HIGH_VALUE:
        action = NextAction(
            "high_value_idle",
            f"Re-engage high-value deal: {deal.name}",
            f"{reason} This deal is worth {deal.amount:,.0f} {deal.currency}.",
            "high",
        )
    elif days_to_close is not None and days_to_close <= CLOSE_SOON_DAYS:
        action = NextAction(
            "closing_soon",
            f"Agree a closing plan: {deal.name}",
            f"This deal is expected to close on {deal.expected_close_date}. Confirm the decision process.",
            "med",
        )
    return Assessment(health, reason, action)
