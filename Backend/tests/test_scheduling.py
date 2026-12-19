"""Availability parsing and matching."""

from datetime import UTC, date, datetime, time, timedelta
from zoneinfo import ZoneInfo

import pytest

from app.services.phone import normalize_phone
from app.services.scheduling import (
    Availability,
    _candidate_starts,
    parse_blocked_days,
    parse_clock,
    parse_weekdays,
    parse_windows,
)


def test_parsing_free_text_preferences() -> None:
    assert parse_weekdays("Mon-Wed, Fri") == {0, 1, 2, 4}
    assert parse_weekdays("Sat-Mon") == {5, 6, 0}
    assert parse_weekdays("whenever") == frozenset()
    assert parse_clock("9:30 am") == time(9, 30)
    assert parse_clock("late") is None
    assert parse_windows("09:00-11:00; 16:00-14:00") == ((time(9), time(11)),)
    assert parse_blocked_days("Fri, 2026-12-25") == ({4}, {date(2026, 12, 25)})


def _accepts(availability: Availability, start: datetime, minutes: int = 60) -> bool:
    return availability.accepts(start, start + timedelta(minutes=minutes))


def test_availability_uses_local_time_and_never_crosses_midnight() -> None:
    new_york = Availability(timezone=ZoneInfo("America/New_York"))
    monday = datetime(2026, 3, 16, tzinfo=UTC)
    assert _accepts(new_york, monday.replace(hour=13))  # 09:00 local
    assert not _accepts(new_york, monday.replace(hour=12))  # 08:00 local
    assert not _accepts(new_york, monday.replace(hour=20, minute=30))  # ends 17:30 local

    late = Availability(timezone=ZoneInfo("UTC"), start=time(9), end=time(23, 59))
    assert not _accepts(late, monday.replace(hour=23, minute=30))


@pytest.mark.parametrize("zone", ["America/New_York", "Europe/London", "Asia/Kolkata", "Pacific/Chatham", "UTC"])
@pytest.mark.parametrize("now", [datetime(2027, 3, 11, 3, tzinfo=UTC), datetime(2027, 10, 28, 3, tzinfo=UTC)])
def test_suggestions_keep_office_hours_when_clocks_change(zone, now) -> None:
    office = Availability(timezone=ZoneInfo(zone))
    half_hour = timedelta(minutes=30)
    starts = [start for start in _candidate_starts(office, now) if office.accepts(start, start + half_hour)]
    assert starts == sorted(set(starts))
    by_day: dict[date, list[time]] = {}
    for start in starts:
        local = start.astimezone(office.timezone)
        by_day.setdefault(local.date(), []).append(local.time())
    full_days = [times for times in by_day.values() if times[0] == time(9)]
    assert len(full_days) >= 4
    assert all(len(times) == 16 and times[-1] == time(16, 30) for times in full_days)


@pytest.mark.parametrize("value", ["(415) 555-0100", "+1 415 555 0100", "001 415 555 0100", "14155550100"])
def test_phone_numbers_are_normalized(value) -> None:
    assert normalize_phone(value) == "+14155550100"


@pytest.mark.parametrize("value", ["", "555-0100", "call me", "+0123"])
def test_bad_phone_numbers_are_rejected(value) -> None:
    with pytest.raises(ValueError):
        normalize_phone(value)
