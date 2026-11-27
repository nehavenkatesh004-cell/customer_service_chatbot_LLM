"""Task 1 - update scheduler.

A small state machine driven by tick(). In production scripts/run_scheduler.py
calls tick() every 30 seconds with the system clock; in tests and the hidden
evaluation a FakeClock is advanced to simulate days, outages and windows.

  idle --(update_time)--> build
  build --error--> waiting_retry (+15 min, then +30, then +60) --> failed
  build --rejected by quality gate--> idle (alert)
  build --approved--> pending_activation --(inside maintenance window)--> probation
  probation --health check fails within 5 min--> automatic rollback --> idle
  probation --5 min healthy--> idle (committed)
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Callable

from ..clock import Clock, SystemClock
from ..config import Settings, get_settings
from ..core.monitoring import Monitor
from ..rag.assistant import KnowledgeAssistant
from .pipeline import KnowledgeBasePipeline

DAYS = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]


def _hm(value: str) -> tuple[int, int]:
    h, m = str(value).split(":")
    return int(h), int(m)


def in_maintenance_window(now: datetime, window: dict) -> bool:
    """Supports windows that cross midnight (e.g. 23:00-02:00)."""
    if not window:
        return True
    sh, sm = _hm(window.get("start", "00:00"))
    eh, em = _hm(window.get("end", "23:59"))
    days = [d.lower()[:3] for d in window.get("days", DAYS)]
    minutes = now.hour * 60 + now.minute
    start, end = sh * 60 + sm, eh * 60 + em
    if start <= end:
        return DAYS[now.weekday()] in days and start <= minutes < end
    # crosses midnight: the part after midnight belongs to the previous day's window
    if minutes >= start:
        return DAYS[now.weekday()] in days
    if minutes < end:
        return DAYS[(now.weekday() - 1) % 7] in days
    return False


@dataclass
class SchedulerState:
    status: str = "idle"          # idle | waiting_retry | pending_activation | probation | failed
    next_run_at: datetime | None = None
    next_retry_at: datetime | None = None
    attempt: int = 0
    candidate: str | None = None
    probation_until: datetime | None = None
    last_result: dict | None = None
    log: list[dict] = field(default_factory=list)


class UpdateScheduler:
    def __init__(self, pipeline: KnowledgeBasePipeline, settings: Settings | None = None,
                 clock: Clock | None = None, monitor: Monitor | None = None,
                 health_check: Callable[[], bool] | None = None,
                 on_activate: Callable[[list], None] | None = None):
        self.pipeline = pipeline
        self.settings = settings or pipeline.settings or get_settings()
        self.clock = clock or pipeline.clock or SystemClock()
        self.monitor = monitor or pipeline.monitor
        self.health_check = health_check or self.default_health_check
        self.on_activate = on_activate
        self.state = SchedulerState()
        self.state.next_run_at = self._next_scheduled(self.clock.now())

    # -------------------------------------------------------------- config
    def _cfg(self, key, default=None):
        return self.settings.get(f"kb_pipeline.{key}", default)

    def _next_scheduled(self, after: datetime) -> datetime:
        h, m = _hm(self._cfg("schedule.update_time", "02:00"))
        candidate = after.replace(hour=h, minute=m, second=0, microsecond=0)
        return candidate if candidate > after else candidate + timedelta(days=1)

    def reschedule(self) -> None:
        """Call after changing schedule.update_time at runtime."""
        self.state.next_run_at = self._next_scheduled(self.clock.now())

    def _log(self, event: str, **data) -> None:
        row = {"at": self.clock.now().isoformat(timespec="minutes"), "event": event, **data}
        self.state.log.append(row)

    # ---------------------------------------------------------------- tick
    def tick(self) -> str:
        now = self.clock.now()
        s = self.state
        if s.status == "probation":
            self._probation_step(now)
        elif s.status == "pending_activation":
            self._try_activate(now)
        elif s.status == "waiting_retry" and now >= s.next_retry_at:
            self.run_update()
        elif s.status in ("idle", "failed") and s.next_run_at and now >= s.next_run_at:
            s.next_run_at = self._next_scheduled(now)
            s.attempt = 0
            self.run_update()
        return s.status

    def run_update(self) -> None:
        s = self.state
        now = self.clock.now()
        try:
            result = self.pipeline.build_candidate()
        except Exception as exc:   # outage, IO error, crash -> retry with back-off
            delays = self._cfg("schedule.retry_delays_minutes", [15, 30, 60])
            self.monitor.record_event("update_attempt_failed", {"attempt": s.attempt + 1, "error": str(exc)})
            if s.attempt < len(delays):
                s.next_retry_at = now + timedelta(minutes=delays[s.attempt])
                s.attempt += 1
                s.status = "waiting_retry"
                self._log("build_failed", error=str(exc), retry_at=s.next_retry_at.isoformat(timespec="minutes"),
                          retry_number=s.attempt)
            else:
                s.status = "failed"
                s.next_retry_at = None
                self._log("build_failed_final", error=str(exc), attempts=s.attempt + 1)
                self.monitor.record_event("update_failed", {"attempts": s.attempt + 1, "error": str(exc)})
            return
        s.attempt = 0
        s.next_retry_at = None
        s.last_result = result.as_dict()
        if result.status == "no_changes":
            s.status = "idle"
            self._log("no_changes", quarantined=len(result.quarantined), duplicates=len(result.duplicates))
        elif result.status == "rejected":
            s.status = "idle"
            self._log("rejected", version=result.version, reason=result.reason)
        else:
            s.status = "pending_activation"
            s.candidate = result.version
            self._log("approved", version=result.version)
            self._try_activate(now)

    def _try_activate(self, now: datetime) -> None:
        s = self.state
        if not in_maintenance_window(now, self._cfg("maintenance_window", {})):
            return   # approved updates wait for the window
        self.pipeline.activate(s.candidate)
        s.status = "probation"
        s.probation_until = now + timedelta(minutes=self._cfg("health_check.probation_minutes", 5))
        self._log("activated", version=s.candidate, probation_until=s.probation_until.isoformat(timespec="minutes"))
        if self.on_activate:
            self.on_activate(self.pipeline.documents())
        self._probation_step(now)

    def _probation_step(self, now: datetime) -> None:
        s = self.state
        try:
            healthy = bool(self.health_check())
        except Exception:
            healthy = False
        if not healthy and now <= s.probation_until:
            target = self.pipeline.rollback(reason=f"health check failed after activating {s.candidate}")
            self._log("auto_rollback", bad_version=s.candidate, restored=target)
            s.status, s.candidate, s.probation_until = "idle", None, None
            if self.on_activate:
                self.on_activate(self.pipeline.documents())
            return
        if now >= s.probation_until:
            self._log("committed", version=s.candidate)
            s.status, s.candidate, s.probation_until = "idle", None, None

    # --------------------------------------------------------- health check
    def default_health_check(self) -> bool:
        """Smoke test the active version: answers come back fast and grounded."""
        cfg = self._cfg("health_check", {})
        docs = self.pipeline.documents()
        if not docs:
            return False
        ka = KnowledgeAssistant(docs, settings=self.settings, clock=self.clock)
        probes = ["What is the refund window?", "Do you provide any virtual internship?",
                  "I was charged twice for one course"]
        ok = 0
        for q in probes:
            t0 = time.perf_counter()
            ans = ka.answer(q)
            ms = (time.perf_counter() - t0) * 1000
            self.monitor.record_request(ms, ok=ans.answered, confidence=ans.confidence, component="health_check")
            if ans.answered and ans.citations and ms <= cfg.get("max_latency_ms", 1500):
                ok += 1
        return ok / len(probes) >= cfg.get("min_success_rate", 1.0)
