"""Find meeting times that suit the team and the contact."""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import lock_key
from app.models import Contact, Deal, Meeting, Team
from app.schemas.ai import (
    SchedulerAvailabilitySummary,
    SchedulerBookRequest,
    SchedulerSuggestedSlot,
    SchedulerSuggestRequest,
    SchedulerSuggestResponse,
)
from app.schemas.crm import MeetingCreate
from app.services.deals import get_deal_or_404
from app.services.lookups import require_in_team
from app.services.meetings import create_meeting

DEFAULT_DAYS = "Mon-Fri"
DEFAULT_START = time(9)
DEFAULT_END = time(17)
MAX_SUGGESTIONS = 4
SEARCH_DAYS = 7
SLOT_STEP = timedelta(minutes=30)
_WEEKDAYS = ("mon", "tue", "wed", "thu", "fri", "sat", "sun")


@dataclass(frozen=True, slots=True)
class Availability:
    """When someone can meet, in their own timezone."""

    timezone: ZoneInfo
    days_label: str = DEFAULT_DAYS
    weekdays: frozenset[int] = frozenset(range(5))
    start: time = DEFAULT_START
    end: time = DEFAULT_END
    windows_label: str | None = None
    windows: tuple[tuple[time, time], ...] = ()
    blocked_label: str | None = None
    blocked_weekdays: frozenset[int] = field(default_factory=frozenset)
    blocked_dates: frozenset[date] = field(default_factory=frozenset)

    def accepts(self, starts_at: datetime, ends_at: datetime) -> bool:
        local_start = starts_at.astimezone(self.timezone)
        local_end = ends_at.astimezone(self.timezone)
        day = local_start.date()
        if local_end.date() != day or day.weekday() not in self.weekdays:
            return False
        if day.weekday() in self.blocked_weekdays or day in self.blocked_dates:
            return False
        first, last = local_start.time(), local_end.time()
        if not self.start <= first < last <= self.end:
            return False
        return not self.windows or any(start <= first and last <= end for start, end in self.windows)

    def summary(self) -> SchedulerAvailabilitySummary:
        hours = f"{self.start:%H:%M}-{self.end:%H:%M}"
        details = [f"{self.days_label} {hours} ({self.timezone.key})"]
        if self.windows_label:
            details.append(f"prefers {self.windows_label}")
        if self.blocked_label:
            details.append(f"not {self.blocked_label}")
        return SchedulerAvailabilitySummary(
            timezone=self.timezone.key,
            working_days=self.days_label,
            working_hours_start=f"{self.start:%H:%M}",
            working_hours_end=f"{self.end:%H:%M}",
            preferred_meeting_windows=self.windows_label,
            blocked_days=self.blocked_label,
            summary="; ".join(details),
        )


async def suggest_slots(
    db: AsyncSession, payload: SchedulerSuggestRequest, *, team_id: UUID
) -> SchedulerSuggestResponse:
    """Suggest the next times that work for both sides within a week."""
    contact, _ = await _load_parties(db, payload.contact_id, payload.deal_id, team_id=team_id)
    team = await db.get_one(Team, team_id)
    ours = Availability(timezone=load_timezone(payload.timezone, team.timezone))
    theirs = contact_availability(contact, fallback_timezone=team.timezone)
    now = datetime.now(UTC)
    busy = await _busy_times(db, team_id=team_id, start=now, end=now + timedelta(days=SEARCH_DAYS + 1))

    slots: list[SchedulerSuggestedSlot] = []
    for starts_at in _candidate_starts(ours, now):
        ends_at = starts_at + timedelta(minutes=payload.duration_minutes)
        if not ours.accepts(starts_at, ends_at) or not theirs.accepts(starts_at, ends_at):
            continue
        if any(start < ends_at and end > starts_at for start, end in busy):
            continue
        our_label = _label(starts_at, ours.timezone)
        slots.append(
            SchedulerSuggestedSlot(
                starts_at=starts_at,
                ends_at=ends_at,
                label=our_label,
                your_time_label=our_label,
                customer_time_label=_label(starts_at, theirs.timezone),
                your_timezone=ours.timezone.key,
                customer_timezone=theirs.timezone.key,
                duration_minutes=payload.duration_minutes,
            )
        )
        if len(slots) == MAX_SUGGESTIONS:
            break

    name = contact.full_name if contact else "your team"
    message = (
        f"Found {len(slots)} times that work for {name}."
        if slots
        else "No shared times in the next week. Try a shorter meeting or agree a time by email."
    )
    return SchedulerSuggestResponse(
        slots=slots, message=message, your_availability=ours.summary(), customer_availability=theirs.summary()
    )


async def book_slot(
    db: AsyncSession, payload: SchedulerBookRequest, *, team_id: UUID, actor_id: str | None = None
) -> Meeting:
    """Book a suggested time after checking that it is still free."""
    contact, deal = await _load_parties(db, payload.contact_id, payload.deal_id, team_id=team_id)
    if contact is None and deal is None:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Choose a contact or a deal.")
    starts_at = payload.starts_at.astimezone(UTC)
    ends_at = starts_at + timedelta(minutes=payload.duration_minutes)
    if starts_at <= datetime.now(UTC):
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Choose a time in the future.")

    await lock_key(db, "calendar", team_id)
    if await _busy_times(db, team_id=team_id, start=starts_at, end=ends_at):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="That time is no longer free.")
    with_whom = contact.full_name if contact else deal.name if deal else ""
    meeting = MeetingCreate(
        title=(f"{deal.name}: next steps" if deal else f"Call with {with_whom}")[:255],
        starts_at=starts_at,
        ends_at=ends_at,
        timezone=payload.timezone,
        location="Video call",
        meeting_type="followup",
        reminder_minutes=15,
        contact_id=contact.id if contact else None,
        deal_id=deal.id if deal else None,
        account_id=(deal.account_id if deal else None) or (contact.account_id if contact else None),
    )
    return await create_meeting(db, meeting, team_id=team_id, actor_id=actor_id)


async def _load_parties(
    db: AsyncSession, contact_id: UUID | None, deal_id: UUID | None, *, team_id: UUID
) -> tuple[Contact | None, Deal | None]:
    deal = await get_deal_or_404(db, deal_id, team_id=team_id) if deal_id else None
    if deal is not None and deal.stage.is_closed:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="This deal is closed.")
    if contact_id is not None:
        return await require_in_team(db, Contact, contact_id, team_id=team_id), deal
    return (deal.contact if deal else None), deal


async def _busy_times(
    db: AsyncSession, *, team_id: UUID, start: datetime, end: datetime
) -> list[tuple[datetime, datetime]]:
    result = await db.execute(
        select(Meeting.starts_at, Meeting.ends_at).where(
            Meeting.team_id == team_id,
            Meeting.status == "scheduled",
            Meeting.starts_at < end,
            Meeting.ends_at > start,
        )
    )
    return [(row.starts_at, row.ends_at) for row in result]


def _candidate_starts(availability: Availability, now: datetime) -> Iterator[datetime]:
    first_day = now.astimezone(availability.timezone).date()
    for offset in range(SEARCH_DAYS + 1):
        opening = datetime.combine(
            first_day + timedelta(days=offset), availability.start, tzinfo=availability.timezone
        ).astimezone(UTC)
        for step in range(48):
            starts_at = opening + step * SLOT_STEP
            if starts_at > now:
                yield starts_at


# --- Parsing contact preferences ----------------------------------------------
# These fields are free text, so anything that cannot be understood falls back to defaults.


def contact_availability(contact: Contact | None, *, fallback_timezone: str) -> Availability:
    """Read a contact's meeting preferences."""
    if contact is None:
        return Availability(timezone=load_timezone(fallback_timezone))
    weekdays = parse_weekdays(contact.working_days or "")
    start = parse_clock(contact.working_hours_start) or DEFAULT_START
    end = parse_clock(contact.working_hours_end) or DEFAULT_END
    if start >= end:
        start, end = DEFAULT_START, DEFAULT_END
    blocked_weekdays, blocked_dates = parse_blocked_days(contact.blocked_days or "")
    windows = parse_windows(contact.preferred_meeting_windows or "")
    return Availability(
        timezone=load_timezone(contact.preferred_timezone, fallback_timezone),
        days_label=contact.working_days if contact.working_days and weekdays else DEFAULT_DAYS,
        weekdays=weekdays or frozenset(range(5)),
        start=start,
        end=end,
        windows_label=contact.preferred_meeting_windows if windows else None,
        windows=windows,
        blocked_label=contact.blocked_days if blocked_weekdays or blocked_dates else None,
        blocked_weekdays=blocked_weekdays,
        blocked_dates=blocked_dates,
    )


def load_timezone(*names: str | None) -> ZoneInfo:
    """Return the first valid timezone, or UTC."""
    for name in names:
        if name:
            try:
                return ZoneInfo(name)
            except (ZoneInfoNotFoundError, ValueError):
                continue
    return ZoneInfo("UTC")


def parse_clock(value: str | None) -> time | None:
    """Read 09:00, 9:30 AM or 9 AM."""
    for pattern in ("%H:%M", "%I:%M %p", "%I%p", "%I %p"):
        try:
            return datetime.strptime((value or "").strip().upper(), pattern).time()
        except ValueError:
            continue
    return None


def parse_weekdays(value: str) -> frozenset[int]:
    """Read lists and ranges such as Mon-Thu, Sat."""
    days: set[int] = set()
    for part in re.split(r"[;,]", value.lower()):
        first, separator, last = (piece.strip() for piece in part.partition("-"))
        start, end = _weekday(first), _weekday(last)
        if start is None:
            continue
        if separator and end is not None:
            days.update((start + offset) % 7 for offset in range((end - start) % 7 + 1))
        else:
            days.add(start)
    return frozenset(days)


def parse_windows(value: str) -> tuple[tuple[time, time], ...]:
    """Read windows such as 09:00-11:00; 14:00-16:00."""
    windows = []
    for part in re.split(r"[;,]", value):
        first, _, last = part.partition("-")
        start, end = parse_clock(first), parse_clock(last)
        if start and end and start < end:
            windows.append((start, end))
    return tuple(windows)


def parse_blocked_days(value: str) -> tuple[frozenset[int], frozenset[date]]:
    """Read weekdays and ISO dates such as Fri, 2026-12-25."""
    dates: set[date] = set()
    names: list[str] = []
    for part in re.split(r"[;,]", value):
        try:
            dates.add(date.fromisoformat(part.strip()))
        except ValueError:
            names.append(part)
    return parse_weekdays(",".join(names)), frozenset(dates)


def _weekday(name: str) -> int | None:
    return _WEEKDAYS.index(name[:3]) if name[:3] in _WEEKDAYS else None


def _label(value: datetime, timezone: ZoneInfo) -> str:
    return value.astimezone(timezone).strftime("%a %b %d, %I:%M %p")
