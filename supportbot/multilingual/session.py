"""Task 6 - isolated, expiring conversation sessions.

* each session has its own message history, slots and language: nothing is
  shared between simultaneous customers (per-session objects + a lock)
* the last N messages (config, >= 10) are kept as context
* a session ends after 30 minutes of inactivity (configurable)
* if the same customer returns within 24 hours (configurable) the new session
  is seeded with the previous conversation summary and slots; otherwise a
  fresh session starts
"""
from __future__ import annotations

import threading
import uuid
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..clock import Clock, SystemClock
from ..config import Settings, get_settings
from ..security.masking import mask_text


@dataclass
class Message:
    role: str            # customer | bot
    text: str
    language: str
    at: datetime
    intents: list[str] = field(default_factory=list)


@dataclass
class Session:
    session_id: str
    customer_id: str
    started_at: datetime
    last_active: datetime
    context_size: int
    language: str | None = None
    status: str = "active"
    slots: dict = field(default_factory=dict)            # order_id, product, date, name, ...
    restored_summary: str | None = None
    restored_intents: list = field(default_factory=list)
    pending_clarification: str | None = None
    messages: deque = field(default=None)
    history_count: int = 0

    def __post_init__(self):
        if self.messages is None:
            self.messages = deque(maxlen=self.context_size)

    def add(self, role: str, text: str, language: str, at: datetime, intents=None) -> None:
        self.messages.append(Message(role, text, language, at, list(intents or [])))
        self.history_count += 1
        self.last_active = at

    def context(self) -> list[Message]:
        return list(self.messages)

    def last_intents(self) -> list[str]:
        for m in reversed(self.messages):
            if m.role == "customer" and m.intents:
                return m.intents
        return list(self.restored_intents)

    def summary(self) -> str:
        intents = []
        for m in self.messages:
            for i in m.intents:
                if i not in intents:
                    intents.append(i)
        public = ("order_id", "product", "date")       # internal flags never go into the summary
        slot_txt = ", ".join(f"{k.replace('_', ' ')} {self.slots[k]}" for k in public if self.slots.get(k))
        last_customer = next((m.text for m in reversed(self.messages) if m.role == "customer"), "")
        return mask_text(
            f"Language: {self.language or 'unknown'}. Topics: {', '.join(intents) or 'none'}. "
            f"Details: {slot_txt or 'none'}. Last customer message: \"{last_customer[:120]}\"")


@dataclass
class _Archive:
    summary: str
    slots: dict
    language: str | None
    ended_at: datetime
    intents: list = field(default_factory=list)


class SessionManager:
    def __init__(self, settings: Settings | None = None, clock: Clock | None = None):
        self.settings = settings or get_settings()
        self.clock = clock or SystemClock()
        self._sessions: dict[str, Session] = {}
        self._archives: dict[str, _Archive] = {}
        self._lock = threading.RLock()

    def _cfg(self, key, default):
        return self.settings.get(f"multilingual.{key}", default)

    @property
    def timeout(self) -> timedelta:
        return timedelta(minutes=float(self._cfg("inactivity_timeout_minutes", 30)))

    @property
    def restore_window(self) -> timedelta:
        return timedelta(hours=float(self._cfg("restore_within_hours", 24)))

    # ----------------------------------------------------------- lifecycle
    def sweep(self) -> list[str]:
        """End every session inactive for longer than the timeout."""
        now = self.clock.now()
        ended = []
        with self._lock:
            for sid, s in list(self._sessions.items()):
                if s.status == "active" and now - s.last_active >= self.timeout:
                    self._end(s, s.last_active + self.timeout)
                    ended.append(sid)
        return ended

    def _end(self, s: Session, at: datetime) -> None:
        s.status = "ended"
        self._archives[s.customer_id] = _Archive(s.summary(), dict(s.slots), s.language, at, s.last_intents())

    def end(self, session_id: str) -> None:
        with self._lock:
            s = self._sessions.get(session_id)
            if s and s.status == "active":
                self._end(s, self.clock.now())

    def get_or_create(self, customer_id: str, session_id: str | None = None) -> tuple[Session, str]:
        """Returns (session, event) where event is continued | new | restored | expired_new."""
        self.sweep()
        now = self.clock.now()
        with self._lock:
            if session_id and session_id in self._sessions:
                s = self._sessions[session_id]
                if s.customer_id != customer_id:
                    raise PermissionError("session belongs to another customer")
                if s.status == "active":
                    return s, "continued"
            if not session_id:     # same customer, no id given: continue their active session
                for s in self._sessions.values():
                    if s.customer_id == customer_id and s.status == "active":
                        return s, "continued"
            ctx = max(10, int(self._cfg("context_messages", 10)))
            new = Session(session_id if session_id and session_id not in self._sessions else uuid.uuid4().hex[:12],
                          customer_id, now, now, ctx)
            event = "new"
            arch = self._archives.get(customer_id)
            if arch:
                if now - arch.ended_at <= self.restore_window:
                    new.restored_summary = arch.summary
                    new.slots = dict(arch.slots)
                    new.language = arch.language
                    new.restored_intents = list(arch.intents)
                    event = "restored"
                else:
                    event = "expired_new"
                del self._archives[customer_id]
            self._sessions[new.session_id] = new
            return new, event

    def get(self, session_id: str) -> Session | None:
        return self._sessions.get(session_id)

    def active_sessions(self) -> list[Session]:
        return [s for s in self._sessions.values() if s.status == "active"]
