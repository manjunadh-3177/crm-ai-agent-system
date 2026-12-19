"""Meeting service layer."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from fastapi import HTTPException, status
from icalendar import Calendar, Event
from sqlalchemy import Select, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.events import emit_event
from app.models import Meeting
from app.schemas.crm import MeetingCreate, MeetingUpdate
from app.services.audit import log_audit
from app.services.automations import run_trigger
from app.services.deal_activity import record_deal_activity
from app.services.lookups import require_links_in_team


def _detail_query() -> Select[Meeting]:
    return select(Meeting).options(
        selectinload(Meeting.contact), selectinload(Meeting.deal), selectinload(Meeting.account)
    )


async def list_meetings(
    db: AsyncSession,
    *,
    team_id: UUID,
    status_filter: str | None = None,
    type_filter: str | None = None,
) -> list[Meeting]:
    """Return the team's meetings in date order."""
    query = _detail_query().where(Meeting.team_id == team_id)
    if status_filter:
        query = query.where(Meeting.status == status_filter)
    if type_filter:
        query = query.where(Meeting.meeting_type == type_filter)
    result = await db.execute(query.order_by(Meeting.starts_at))
    return list(result.scalars())


async def get_upcoming_meetings(db: AsyncSession, *, team_id: UUID, limit: int = 5) -> list[Meeting]:
    """Return the next scheduled meetings, including one in progress."""
    result = await db.execute(
        _detail_query()
        .where(Meeting.team_id == team_id, Meeting.status == "scheduled", Meeting.ends_at > datetime.now(UTC))
        .order_by(Meeting.starts_at)
        .limit(limit)
    )
    return list(result.scalars())


async def get_meeting_or_404(db: AsyncSession, meeting_id: UUID, *, team_id: UUID, lock: bool = False) -> Meeting:
    """Return the record with its related records, freshly loaded.

    Lock it before changing it, so that two changes at the same moment do not undo each other.
    """
    query = (
        _detail_query()
        .where(Meeting.id == meeting_id, Meeting.team_id == team_id)
        .execution_options(populate_existing=True)
    )
    if lock:
        query = query.with_for_update(of=Meeting)
    meeting = await db.scalar(query)
    if meeting is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Meeting not found.")
    return meeting


async def create_meeting(
    db: AsyncSession,
    payload: MeetingCreate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
    actor_type: str = "user",
) -> Meeting:
    """Schedule a meeting."""
    _check_times(payload.starts_at, payload.ends_at)
    await require_links_in_team(
        db,
        team_id=team_id,
        contact_id=payload.contact_id,
        deal_id=payload.deal_id,
        account_id=payload.account_id,
    )
    meeting = Meeting(team_id=team_id, status="scheduled", **payload.model_dump())
    db.add(meeting)
    await db.flush()
    await _audit(db, meeting, "meeting.created", actor_type=actor_type, actor_id=actor_id)
    if actor_type == "user":
        await record_deal_activity(db, team_id=team_id, deal_id=meeting.deal_id, contact_id=meeting.contact_id)
    await db.commit()
    await _announce(meeting, "meeting.created")
    return await get_meeting_or_404(db, meeting.id, team_id=team_id)


async def update_meeting(
    db: AsyncSession,
    meeting_id: UUID,
    payload: MeetingUpdate,
    *,
    team_id: UUID,
    actor_id: str | None = None,
) -> Meeting:
    """Change a meeting."""
    meeting = await get_meeting_or_404(db, meeting_id, team_id=team_id, lock=True)
    changes = payload.model_dump(exclude_unset=True)
    _check_times(changes.get("starts_at", meeting.starts_at), changes.get("ends_at", meeting.ends_at))
    await require_links_in_team(
        db,
        team_id=team_id,
        contact_id=changes.get("contact_id"),
        deal_id=changes.get("deal_id"),
        account_id=changes.get("account_id"),
    )
    for field, value in changes.items():
        setattr(meeting, field, value)
    await _audit(db, meeting, "meeting.updated", actor_id=actor_id, updated_fields=sorted(changes))
    await db.commit()
    await _announce(meeting, "meeting.updated")
    return await get_meeting_or_404(db, meeting.id, team_id=team_id)


async def mark_completed(
    db: AsyncSession, meeting_id: UUID, *, team_id: UUID, actor_id: str | None = None
) -> Meeting:
    """Mark a scheduled meeting as held."""
    meeting = await _close(db, meeting_id, "completed", team_id=team_id, actor_id=actor_id)
    await run_trigger(
        team_id,
        "meeting.completed",
        {
            "id": str(meeting.id),
            "contact_id": str(meeting.contact_id) if meeting.contact_id else None,
            "deal_id": str(meeting.deal_id) if meeting.deal_id else None,
            "account_id": str(meeting.account_id) if meeting.account_id else None,
        },
    )
    return meeting


async def cancel_meeting(
    db: AsyncSession, meeting_id: UUID, *, team_id: UUID, actor_id: str | None = None
) -> Meeting:
    """Cancel a scheduled meeting."""
    return await _close(db, meeting_id, "cancelled", team_id=team_id, actor_id=actor_id)


async def _close(
    db: AsyncSession, meeting_id: UUID, new_status: str, *, team_id: UUID, actor_id: str | None
) -> Meeting:
    meeting = await get_meeting_or_404(db, meeting_id, team_id=team_id, lock=True)
    if meeting.status != "scheduled":
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=f"This meeting is already {meeting.status}.")
    meeting.status = new_status
    await _audit(db, meeting, f"meeting.{new_status}", actor_id=actor_id)
    if new_status == "completed":
        await record_deal_activity(db, team_id=team_id, deal_id=meeting.deal_id, contact_id=meeting.contact_id)
    await db.commit()
    await _announce(meeting, f"meeting.{new_status}")
    return meeting


async def delete_meeting(
    db: AsyncSession, meeting_id: UUID, *, team_id: UUID, actor_id: str | None = None
) -> None:
    """Delete a meeting."""
    meeting = await get_meeting_or_404(db, meeting_id, team_id=team_id, lock=True)
    await _audit(db, meeting, "meeting.deleted", actor_id=actor_id)
    await db.delete(meeting)
    await db.commit()
    await _announce(meeting, "meeting.deleted")


async def generate_ics(db: AsyncSession, meeting_id: UUID, *, team_id: UUID) -> bytes:
    """Return the meeting as an iCalendar file."""
    meeting = await get_meeting_or_404(db, meeting_id, team_id=team_id, lock=True)
    event = Event()
    event.add("uid", f"{meeting.id}@acufy-crm")
    event.add("summary", meeting.title)
    event.add("dtstart", meeting.starts_at.astimezone(UTC))
    event.add("dtend", meeting.ends_at.astimezone(UTC))
    event.add("dtstamp", datetime.now(UTC))
    event.add("status", "CANCELLED" if meeting.status == "cancelled" else "CONFIRMED")
    if meeting.description:
        event.add("description", meeting.description)
    if meeting.location:
        event.add("location", meeting.location)

    calendar = Calendar()
    calendar.add("prodid", "-//Acufy CRM//Calendar//EN")
    calendar.add("version", "2.0")
    calendar.add_component(event)
    return calendar.to_ical()


def _check_times(starts_at: datetime, ends_at: datetime) -> None:
    if ends_at <= starts_at:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST, detail="The meeting must end after it starts."
        )


async def _announce(meeting: Meeting, name: str) -> None:
    await emit_event(name, {"id": str(meeting.id), "team_id": str(meeting.team_id)})


async def _audit(
    db: AsyncSession,
    meeting: Meeting,
    action: str,
    *,
    actor_type: str = "user",
    actor_id: str | None = None,
    **metadata: Any,
) -> None:
    await log_audit(
        db,
        action=action,
        entity_type="meeting",
        entity_id=str(meeting.id),
        actor_type=actor_type,
        actor_id=actor_id,
        team_id=meeting.team_id,
        metadata={
            "title": meeting.title,
            "starts_at": meeting.starts_at.isoformat(),
            "deal_id": str(meeting.deal_id) if meeting.deal_id else None,
            "contact_id": str(meeting.contact_id) if meeting.contact_id else None,
            **metadata,
        },
    )
