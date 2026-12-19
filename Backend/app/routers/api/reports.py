"""Report routes."""

from fastapi import APIRouter

from app.routers.deps import Db, Manager
from app.schemas.crm import CalendarDate, ReportsPerformanceRead, ReportsPipelineRead, ReportsSummaryRead
from app.services import analytics
from app.services.analytics import ReportPeriod

router = APIRouter(prefix="/reports", tags=["reports"])


@router.get("/summary", response_model=ReportsSummaryRead)
async def get_summary(
    db: Db,
    auth: Manager,
    period: ReportPeriod = "this_month",
    start_date: CalendarDate | None = None,
    end_date: CalendarDate | None = None,
) -> ReportsSummaryRead:
    """Return headline numbers."""
    return await analytics.get_reports_summary(
        db, team_id=auth.team_id, period=period, start_date=start_date, end_date=end_date
    )


@router.get("/pipeline", response_model=ReportsPipelineRead)
async def get_pipeline(
    db: Db,
    auth: Manager,
    period: ReportPeriod = "this_month",
    start_date: CalendarDate | None = None,
    end_date: CalendarDate | None = None,
) -> ReportsPipelineRead:
    """Return the value of each stage."""
    return await analytics.get_reports_pipeline(
        db, team_id=auth.team_id, period=period, start_date=start_date, end_date=end_date
    )


@router.get("/performance", response_model=ReportsPerformanceRead)
async def get_performance(
    db: Db,
    auth: Manager,
    period: ReportPeriod = "this_month",
    start_date: CalendarDate | None = None,
    end_date: CalendarDate | None = None,
) -> ReportsPerformanceRead:
    """Return work finished in the period."""
    return await analytics.get_reports_performance(
        db, team_id=auth.team_id, period=period, start_date=start_date, end_date=end_date
    )
