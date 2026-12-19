"""Meeting and scheduling routes."""

from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Response, status

from app.models import Meeting
from app.routers.deps import CurrentUser, Db
from app.schemas.ai import SchedulerBookRequest, SchedulerSuggestRequest, SchedulerSuggestResponse
from app.schemas.crm import MeetingCreate, MeetingRead, MeetingType, MeetingUpdate
from app.services import meetings, scheduling

router = APIRouter(prefix="/meetings", tags=["meetings"])


@router.get("", response_model=list[MeetingRead])
async def get_meetings(
    db: Db,
    auth: CurrentUser,
    status_filter: Literal["scheduled", "completed", "cancelled"] | None = None,
    type_filter: MeetingType | None = None,
) -> list[Meeting]:
    """Return the team's meetings."""
    return await meetings.list_meetings(
        db, team_id=auth.team_id, status_filter=status_filter, type_filter=type_filter
    )


@router.get("/upcoming", response_model=list[MeetingRead])
async def get_upcoming(db: Db, auth: CurrentUser) -> list[Meeting]:
    """Return the next five meetings."""
    return await meetings.get_upcoming_meetings(db, team_id=auth.team_id, limit=5)


@router.post("", response_model=MeetingRead, status_code=status.HTTP_201_CREATED)
async def post_meeting(payload: MeetingCreate, db: Db, auth: CurrentUser) -> Meeting:
    """Create a meeting."""
    return await meetings.create_meeting(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/suggest", response_model=SchedulerSuggestResponse)
async def post_suggest(payload: SchedulerSuggestRequest, db: Db, auth: CurrentUser) -> SchedulerSuggestResponse:
    """Suggest times that suit the team and the contact."""
    return await scheduling.suggest_slots(db, payload, team_id=auth.team_id)


@router.post("/book", response_model=MeetingRead, status_code=status.HTTP_201_CREATED)
async def post_book(payload: SchedulerBookRequest, db: Db, auth: CurrentUser) -> Meeting:
    """Book a suggested time."""
    return await scheduling.book_slot(db, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.patch("/{meeting_id}", response_model=MeetingRead)
async def patch_meeting(meeting_id: UUID, payload: MeetingUpdate, db: Db, auth: CurrentUser) -> Meeting:
    """Change a meeting."""
    return await meetings.update_meeting(db, meeting_id, payload, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/{meeting_id}/complete", response_model=MeetingRead)
async def post_complete(meeting_id: UUID, db: Db, auth: CurrentUser) -> Meeting:
    """Mark a meeting as completed."""
    return await meetings.mark_completed(db, meeting_id, team_id=auth.team_id, actor_id=auth.user_id)


@router.post("/{meeting_id}/cancel", response_model=MeetingRead)
async def post_cancel(meeting_id: UUID, db: Db, auth: CurrentUser) -> Meeting:
    """Cancel a meeting."""
    return await meetings.cancel_meeting(db, meeting_id, team_id=auth.team_id, actor_id=auth.user_id)


@router.delete("/{meeting_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_meeting(meeting_id: UUID, db: Db, auth: CurrentUser) -> None:
    """Delete a meeting."""
    await meetings.delete_meeting(db, meeting_id, team_id=auth.team_id, actor_id=auth.user_id)


@router.get("/{meeting_id}/ics", response_class=Response, responses={200: {"content": {"text/calendar": {}}}})
async def get_ics(meeting_id: UUID, db: Db, auth: CurrentUser) -> Response:
    """Return a calendar file for the meeting."""
    return Response(
        content=await meetings.generate_ics(db, meeting_id, team_id=auth.team_id),
        media_type="text/calendar",
        headers={"Content-Disposition": f'attachment; filename="meeting-{meeting_id}.ics"'},
    )
