"""Re-attempt date rules. WHY: today..+3 days IST, never Sunday; Tamil long phrase first."""

from __future__ import annotations

from datetime import date, timedelta

from core.clock import Clock

SLOTS = ("morning", "afternoon", "evening")

# Order matters: check the longer Tamil phrase before the short one ("நாளை" is inside "நாளை மறுநாள்").
DAY_WORDS: tuple[tuple[str, int], ...] = (
    ("நாளை மறுநாள்", 2),
    ("parso", 2),
    ("परसों", 2),
    ("परसो", 2),
    ("day after", 2),
    ("day after tomorrow", 2),
    ("நாளை", 1),
    ("kal", 1),
    ("कल", 1),
    ("tomorrow", 1),
    ("naalai", 1),
    ("aaj", 0),
    ("आज", 0),
    ("today", 0),
    ("இன்று", 0),
)

SLOT_WORDS: tuple[tuple[str, str], ...] = (
    ("subah", "morning"),
    ("morning", "morning"),
    ("सुबह", "morning"),
    ("காலை", "morning"),
    ("dopahar", "afternoon"),
    ("afternoon", "afternoon"),
    ("दोपहर", "afternoon"),
    ("மதியம்", "afternoon"),
    ("shaam", "evening"),
    ("sham", "evening"),
    ("evening", "evening"),
    ("शाम", "evening"),
    ("மாலை", "evening"),
    ("4 baje", "evening"),
    ("5 baje", "evening"),
    ("6 baje", "evening"),
    ("7 baje", "evening"),
)


def allowed_dates(clock: Clock) -> list[date]:
    """Today..today+3 in IST, skipping Sundays."""
    today = clock.today_ist()
    out: list[date] = []
    day = today
    while len(out) < 4 and (day - today).days <= 6:
        if day.weekday() != 6:  # WHY: Sunday = weekday 6; courier does not run.
            out.append(day)
        day += timedelta(days=1)
    return out


def parse_day_offset(text: str) -> int | None:
    low = text.lower()
    for word, offset in DAY_WORDS:
        if word in low:
            return offset
    return None


def parse_slot(text: str) -> str | None:
    low = text.lower()
    for word, slot in SLOT_WORDS:
        if word in low:
            return slot
    return None


def resolve_date(text: str, clock: Clock) -> date | None:
    """Day word -> concrete date, or None when the text names no day."""
    offset = parse_day_offset(text)
    if offset is None:
        return None
    return clock.today_ist() + timedelta(days=offset)


def is_allowed(day: date, clock: Clock) -> bool:
    return day in allowed_dates(clock)
