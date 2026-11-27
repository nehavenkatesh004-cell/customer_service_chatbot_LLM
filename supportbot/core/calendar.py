"""Business calendar: business hours, configured weekends and holidays.

Shared by SLA calculations (Task 3) and after-hours escalation routing (Task 5).
It reads the settings on every call, so runtime changes (a new holiday, new
weekend days, new hours) apply immediately.
"""
from __future__ import annotations

from datetime import date, datetime, time, timedelta

from ..config import Settings, get_settings

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


class BusinessCalendar:
    def __init__(self, settings: Settings | None = None):
        self.settings = settings or get_settings()

    # ---------------------------------------------------------------- config
    @property
    def start(self) -> time:
        h, m = str(self.settings.get("business_calendar.business_hours.start", "09:00")).split(":")
        return time(int(h), int(m))

    @property
    def end(self) -> time:
        h, m = str(self.settings.get("business_calendar.business_hours.end", "18:00")).split(":")
        return time(int(h), int(m))

    @property
    def weekend(self) -> set[str]:
        return {d.lower()[:3] for d in self.settings.get("business_calendar.weekend_days", ["sat", "sun"])}

    @property
    def holidays(self) -> set[date]:
        return {date.fromisoformat(str(d)) for d in self.settings.get("business_calendar.holidays", []) or []}

    # --------------------------------------------------------------- queries
    def is_working_day(self, d: date) -> bool:
        return DAYS[d.weekday()] not in self.weekend and d not in self.holidays

    def is_business_time(self, dt: datetime) -> bool:
        return self.is_working_day(dt.date()) and self.start <= dt.time() < self.end

    def next_business_start(self, dt: datetime) -> datetime:
        """The next moment business time starts (or dt itself if already inside)."""
        if self.is_business_time(dt):
            return dt
        day = dt.date()
        if self.is_working_day(day) and dt.time() < self.start:
            return datetime.combine(day, self.start, dt.tzinfo)
        day += timedelta(days=1)
        for _ in range(370):
            if self.is_working_day(day):
                return datetime.combine(day, self.start, dt.tzinfo)
            day += timedelta(days=1)
        raise RuntimeError("no working day found in a year - check calendar config")

    def business_minutes_between(self, a: datetime, b: datetime) -> float:
        """Business minutes elapsed from a to b (weekends, holidays, nights excluded)."""
        if b <= a:
            return 0.0
        total, day = 0.0, a.date()
        while day <= b.date():
            if self.is_working_day(day):
                ws = datetime.combine(day, self.start, a.tzinfo)
                we = datetime.combine(day, self.end, a.tzinfo)
                lo, hi = max(a, ws), min(b, we)
                if hi > lo:
                    total += (hi - lo).total_seconds() / 60
            day += timedelta(days=1)
        return total

    def add_business_minutes(self, start: datetime, minutes: float) -> datetime:
        """The moment when `minutes` business minutes have elapsed after start."""
        cur = self.next_business_start(start)
        remaining = minutes
        for _ in range(3000):
            day_end = datetime.combine(cur.date(), self.end, cur.tzinfo)
            avail = (day_end - cur).total_seconds() / 60
            if remaining <= avail:
                return cur + timedelta(minutes=remaining)
            remaining -= avail
            cur = self.next_business_start(day_end + timedelta(seconds=1))
        raise RuntimeError("SLA too long for calendar")
