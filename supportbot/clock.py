"""Injectable clocks.

All time-dependent logic (SLA, sessions, maintenance windows, retries, retention,
15-minute escalations) asks a Clock for the time instead of calling
datetime.now(). Tests and the hidden evaluation can then use FakeClock to
simulate time changes instantly.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

DEFAULT_TZ = ZoneInfo("Asia/Kolkata")


class Clock:
    tz = DEFAULT_TZ

    def now(self) -> datetime:  # pragma: no cover - interface
        raise NotImplementedError


class SystemClock(Clock):
    def __init__(self, tz: str | None = None):
        self.tz = ZoneInfo(tz) if tz else DEFAULT_TZ

    def now(self) -> datetime:
        return datetime.now(self.tz)


class FakeClock(Clock):
    """Manually controlled clock for simulations."""

    def __init__(self, start: datetime | str, tz: str | None = None):
        self.tz = ZoneInfo(tz) if tz else DEFAULT_TZ
        if isinstance(start, str):
            start = datetime.fromisoformat(start)
        if start.tzinfo is None:
            start = start.replace(tzinfo=self.tz)
        self._now = start

    def now(self) -> datetime:
        return self._now

    def set(self, when: datetime | str) -> None:
        if isinstance(when, str):
            when = datetime.fromisoformat(when)
        if when.tzinfo is None:
            when = when.replace(tzinfo=self.tz)
        self._now = when

    def advance(self, **kwargs) -> datetime:
        self._now = self._now + timedelta(**kwargs)
        return self._now


def ensure_aware(dt: datetime, tz=DEFAULT_TZ) -> datetime:
    return dt if dt.tzinfo else dt.replace(tzinfo=tz)
