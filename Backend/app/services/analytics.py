"""Pipeline metrics and reports, computed in SQL.

Amounts are added up as entered: there is no currency conversion.
"""

from __future__ import annotations

from datetime import UTC, date, datetime, time, timedelta
from decimal import Decimal
from typing import Any, Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import HTTPException, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.ai.agents.deal_coach import STALLED_DAYS
from app.models import Contact, Deal, DealStage, Meeting, Task, Team
from app.schemas.ai import (
    ForecastDealItem,
    ForecastMetricsResponse,
    ForecastStageMetric,
    ForecastWinLossMetric,
)
from app.schemas.crm import (
    ReportsPerformanceRead,
    ReportsPipelineRead,
    ReportsPipelineStageRead,
    ReportsSummaryRead,
)
from app.services.scheduling import load_timezone

ReportPeriod = Literal["today", "last_7_days", "last_30_days", "this_month", "last_quarter", "this_year", "custom"]

TOP_DEALS_LIMIT = 5
_ZERO = Decimal("0.00")


# --- Forecast metrics ---------------------------------------------------------


async def compute_team_pipeline_metrics(db: AsyncSession, *, team_id: UUID) -> ForecastMetricsResponse:
    """Return the numbers behind the forecast."""
    timezone = await _team_timezone(db, team_id)
    today = datetime.now(timezone).date()
    month_start = today.replace(day=1)
    next_month = _add_months(month_start, 1)

    weighted = Deal.amount * func.coalesce(Deal.probability, 0) / Decimal(100)
    closes_this_month = (Deal.expected_close_date >= month_start) & (Deal.expected_close_date < next_month)
    stages = (
        await db.execute(
            select(
                DealStage.name,
                DealStage.is_closed,
                func.count(Deal.id).label("deal_count"),
                func.count(Deal.amount).label("priced_count"),
                func.coalesce(func.sum(Deal.amount), _ZERO).label("value"),
                func.coalesce(func.sum(weighted), _ZERO).label("weighted_value"),
                func.coalesce(func.sum(weighted).filter(closes_this_month), _ZERO).label("closing_value"),
            )
            .select_from(DealStage)
            .outerjoin(Deal, Deal.stage_id == DealStage.id)
            .where(DealStage.team_id == team_id)
            .group_by(DealStage.id)
            .order_by(DealStage.position)
        )
    ).all()
    open_stages = [stage for stage in stages if not stage.is_closed]
    total = sum((stage.value for stage in open_stages), start=_ZERO)
    priced_count = sum(stage.priced_count for stage in open_stages)
    closed = await _closed_deals(
        db, team_id, start=_midnight(month_start, timezone), end=_midnight(next_month, timezone)
    )

    now = datetime.now(UTC)
    stalled = await _open_deals(
        db,
        team_id,
        Deal.last_activity_at < now - timedelta(days=STALLED_DAYS),
        order_by=(Deal.last_activity_at,),
    )
    top = await _open_deals(
        db, team_id, order_by=(Deal.amount.desc().nulls_last(), Deal.probability.desc().nulls_last())
    )
    return ForecastMetricsResponse(
        deals_by_stage=[ForecastStageMetric(stage=stage.name, count=stage.deal_count) for stage in stages],
        total_pipeline_value=_money(total),
        weighted_pipeline_value=_money(sum((stage.weighted_value for stage in open_stages), start=_ZERO)),
        avg_deal_size=_money(total / priced_count) if priced_count else 0.0,
        stalled_deals=[_deal_item(deal, stalled_days=(now - deal.last_activity_at).days) for deal in stalled],
        won_this_month=_win_loss(closed, "won"),
        lost_this_month=_win_loss(closed, "lost"),
        close_this_month_estimate=_money(sum((stage.closing_value for stage in open_stages), start=_ZERO)),
        top_open_deals=[_deal_item(deal) for deal in top],
    )


async def _open_deals(db: AsyncSession, team_id: UUID, *conditions: Any, order_by: tuple[Any, ...]) -> list[Deal]:
    result = await db.scalars(
        select(Deal)
        .join(DealStage, Deal.stage_id == DealStage.id)
        .options(selectinload(Deal.stage), selectinload(Deal.owner))
        .where(Deal.team_id == team_id, DealStage.is_closed.is_(False), *conditions)
        .order_by(*order_by)
        .limit(TOP_DEALS_LIMIT)
    )
    return list(result)


def _deal_item(deal: Deal, *, stalled_days: int | None = None) -> ForecastDealItem:
    return ForecastDealItem(
        id=deal.id,
        name=deal.name,
        amount=_money(deal.amount) if deal.amount is not None else None,
        currency=deal.currency,
        probability=deal.probability,
        stage=deal.stage.name,
        owner=deal.owner.full_name if deal.owner else None,
        expected_close_date=deal.expected_close_date,
        last_activity_at=deal.last_activity_at,
        stalled_days=stalled_days,
    )


# --- Reports ------------------------------------------------------------------


async def get_reports_summary(
    db: AsyncSession, *, team_id: UUID, period: ReportPeriod, start_date: date | None, end_date: date | None
) -> ReportsSummaryRead:
    """Return what changed in the period, plus what is open right now."""
    start, end = await _period_bounds(db, team_id, period, start_date=start_date, end_date=end_date)
    open_deals = (
        await db.execute(
            select(func.count(Deal.id).label("deal_count"), func.coalesce(func.sum(Deal.amount), _ZERO).label("value"))
            .select_from(Deal)
            .join(DealStage, Deal.stage_id == DealStage.id)
            .where(Deal.team_id == team_id, DealStage.is_closed.is_(False))
        )
    ).one()
    closed = await _closed_deals(db, team_id, start=start, end=end)
    return ReportsSummaryRead(
        new_contacts=await _count(
            db, Contact, Contact.team_id == team_id, Contact.created_at >= start, Contact.created_at < end
        ),
        open_deals=open_deals.deal_count,
        won_deals=closed.get("won", (0, _ZERO))[0],
        lost_deals=closed.get("lost", (0, _ZERO))[0],
        tasks_pending=await _count(db, Task, Task.team_id == team_id, Task.status == "open"),
        meetings_upcoming=await _count(
            db,
            Meeting,
            Meeting.team_id == team_id,
            Meeting.status == "scheduled",
            Meeting.starts_at >= datetime.now(UTC),
        ),
        pipeline_value=open_deals.value,
    )


async def get_reports_pipeline(
    db: AsyncSession, *, team_id: UUID, period: ReportPeriod, start_date: date | None, end_date: date | None
) -> ReportsPipelineRead:
    """Return open stages as they stand now, and closed stages for the period."""
    start, end = await _period_bounds(db, team_id, period, start_date=start_date, end_date=end_date)
    in_report = DealStage.is_closed.is_(False) | ((Deal.closed_at >= start) & (Deal.closed_at < end))
    rows = await db.execute(
        select(
            DealStage.name,
            func.count(Deal.id).filter(in_report).label("deal_count"),
            func.coalesce(func.sum(Deal.amount).filter(in_report), _ZERO).label("value"),
        )
        .select_from(DealStage)
        .outerjoin(Deal, Deal.stage_id == DealStage.id)
        .where(DealStage.team_id == team_id)
        .group_by(DealStage.id)
        .order_by(DealStage.position)
    )
    return ReportsPipelineRead(
        stages=[ReportsPipelineStageRead(stage=row.name, count=row.deal_count, total_value=row.value) for row in rows]
    )


async def get_reports_performance(
    db: AsyncSession, *, team_id: UUID, period: ReportPeriod, start_date: date | None, end_date: date | None
) -> ReportsPerformanceRead:
    """Return work finished in the period."""
    start, end = await _period_bounds(db, team_id, period, start_date=start_date, end_date=end_date)
    closed = await _closed_deals(db, team_id, start=start, end=end)
    return ReportsPerformanceRead(
        period=period,
        closed_deals=sum(count for count, _ in closed.values()),
        won_revenue=closed.get("won", (0, _ZERO))[1],
        meetings_completed=await _count(
            db,
            Meeting,
            Meeting.team_id == team_id,
            Meeting.status == "completed",
            Meeting.updated_at >= start,
            Meeting.updated_at < end,
        ),
        tasks_completed=await _count(
            db, Task, Task.team_id == team_id, Task.status == "done", Task.updated_at >= start, Task.updated_at < end
        ),
    )


# --- Shared -------------------------------------------------------------------


async def _closed_deals(
    db: AsyncSession, team_id: UUID, *, start: datetime, end: datetime
) -> dict[str, tuple[int, Decimal]]:
    """Return (count, value) per closed stage, keyed by lowercase stage name."""
    rows = await db.execute(
        select(
            DealStage.name,
            func.count(Deal.id).label("deal_count"),
            func.coalesce(func.sum(Deal.amount), _ZERO).label("value"),
        )
        .select_from(Deal)
        .join(DealStage, Deal.stage_id == DealStage.id)
        .where(Deal.team_id == team_id, DealStage.is_closed.is_(True), Deal.closed_at >= start, Deal.closed_at < end)
        .group_by(DealStage.id)
    )
    return {row.name.lower(): (row.deal_count, row.value) for row in rows}


async def _count(db: AsyncSession, model: type[Any], *conditions: Any) -> int:
    return await db.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


async def _team_timezone(db: AsyncSession, team_id: UUID) -> ZoneInfo:
    return load_timezone((await db.get_one(Team, team_id)).timezone)


async def _period_bounds(
    db: AsyncSession, team_id: UUID, period: ReportPeriod, *, start_date: date | None, end_date: date | None
) -> tuple[datetime, datetime]:
    """Return [start, end) in the team's timezone."""
    timezone = await _team_timezone(db, team_id)
    if period == "custom":
        if start_date is None or end_date is None or start_date > end_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST, detail="Choose a start date and a later end date."
            )
        first, last = start_date, end_date
    else:
        first, last = period_dates(period, today=datetime.now(timezone).date())
    return _midnight(first, timezone), _midnight(last + timedelta(days=1), timezone)


def period_dates(period: ReportPeriod, *, today: date) -> tuple[date, date]:
    """Return the first and last day of a named period."""
    if period == "today":
        return today, today
    if period == "last_7_days":
        return today - timedelta(days=6), today
    if period == "last_30_days":
        return today - timedelta(days=29), today
    if period == "this_year":
        return today.replace(month=1, day=1), today
    if period == "last_quarter":
        this_quarter = date(today.year, 3 * ((today.month - 1) // 3) + 1, 1)
        return _add_months(this_quarter, -3), this_quarter - timedelta(days=1)
    return today.replace(day=1), today


def _add_months(first_of_month: date, months: int) -> date:
    years, month_index = divmod(first_of_month.month - 1 + months, 12)
    return date(first_of_month.year + years, month_index + 1, 1)


def _midnight(day: date, timezone: ZoneInfo) -> datetime:
    return datetime.combine(day, time.min, tzinfo=timezone)


def _win_loss(closed: dict[str, tuple[int, Decimal]], outcome: str) -> ForecastWinLossMetric:
    count, value = closed.get(outcome, (0, _ZERO))
    return ForecastWinLossMetric(count=count, total_value=_money(value))


def _money(value: Decimal) -> float:
    return round(float(value), 2)
