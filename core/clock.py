"""Injectable clock. WHY: tests freeze any weekday (Sunday rule, +3 day window)."""

from __future__ import annotations

from datetime import date, datetime

from zoneinfo import ZoneInfo

IST = ZoneInfo("Asia/Kolkata")


class Clock:
    def today_ist(self) -> date:
        return datetime.now(IST).date()


class FrozenClock(Clock):
    def __init__(self, day: date) -> None:
        self._day = day

    def today_ist(self) -> date:
        return self._day
