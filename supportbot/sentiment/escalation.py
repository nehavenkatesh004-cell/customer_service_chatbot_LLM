"""Task 5 - escalation rules and after-hours routing.

Conditions (each escalation records which one fired):
  HIGH_RISK_<type>        account compromise, duplicate payment, legal threat -
                          escalated even when the customer writes calmly
  REPEATED_NEGATIVE       >= N negative messages within the last W messages
  UNRESOLVED_NEGATIVE_15M a negative conversation unresolved for > 15 minutes
                          (checked by tick(), so simulated time works)

Routing:
  inside business hours        -> live_agent queue
  outside hours and urgent     -> on_call queue (high-risk is always urgent)
  outside hours and not urgent -> next_working_day queue, scheduled_for = next business start
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from ..clock import Clock, SystemClock
from ..config import Settings, get_settings
from ..core.calendar import BusinessCalendar
from ..security.masking import mask_text
from .analyzer import SentimentResult

HIGH_RISK: dict[str, list[str]] = {
    "account_compromise": [
        r"\b(hack(ed|er)?|compromised|unauthori[sz]ed (login|access|transaction|purchase)s?)\b",
        r"\b(someone|somebody|stranger)\b.{0,40}\b(logged in|login|accessed|using) (to |in(to)? )?my account",
        r"\b(password|email|phone number)\b.{0,30}\bchanged\b.{0,30}\b(not me|without|didn'?t)",
        r"\blogin from (an?other|unknown|new) (device|country|location)",
        r"\b(password|email)\b.{0,10}\b(was|got|has been) changed\b",
        r"\b(account|khata)\b.{0,20}\b(hack|hacked)\b", r"\bcuenta\b.{0,30}\b(hackeada|robada|acceso no autorizado)",
        r"\bcompte\b.{0,30}\b(piraté|pirate|accès non autorisé)", r"अकाउंट.{0,20}हैक",
    ],
    "duplicate_payment": [
        r"\b(charged|debited|deducted|billed|paid)\b.{0,25}\b(twice|two times|double|2 times|again)\b",
        r"\b(double|duplicate|two)\b.{0,15}\b(charge|payment|deduction|debit|transaction)s?\b",
        r"\bpaise?\b.{0,20}\b(do baar|double)\b.{0,15}\b(kat|cut|deduct)", r"\bdo baar\b.{0,20}\b(kat|payment|paise)",
        r"\b(cobrado|cobraron)\b.{0,20}\b(dos veces|doble)", r"\bdébité\b.{0,20}\bdeux fois\b",
        r"दो बार.{0,20}(कटे|कट|पेमेंट)",
    ],
    "legal_threat": [
        r"\b(lawyer|attorney|advocate|legal action|legal notice|sue|suing|court|lawsuit|consumer (forum|court)|police complaint)\b",
        r"\b(abogado|demanda|denuncia|acción legal)\b", r"\b(avocat|poursuite|tribunal|action en justice|plainte)\b",
        r"\b(vakil|case kar(unga|ungi|enge)|court me|consumer forum)\b", r"(वकील|कोर्ट|कानूनी)",
    ],
}
_HR = {k: [re.compile(p, re.IGNORECASE) for p in v] for k, v in HIGH_RISK.items()}
_ids = itertools.count(1)


def detect_high_risk(text: str) -> list[str]:
    return [kind for kind, pats in _HR.items() if any(p.search(text or "") for p in pats)]


@dataclass
class Escalation:
    escalation_id: str
    conversation_id: str
    condition: str
    reason: str
    triggered_at: datetime
    queue: str                      # live_agent | on_call | next_working_day
    scheduled_for: datetime
    urgent: bool
    summary: str
    sentiment: dict

    def as_dict(self) -> dict:
        d = self.__dict__.copy()
        d["triggered_at"] = self.triggered_at.isoformat(timespec="minutes")
        d["scheduled_for"] = self.scheduled_for.isoformat(timespec="minutes")
        return d


@dataclass
class _Conversation:
    conversation_id: str
    messages: list[tuple[datetime, str, SentimentResult]] = field(default_factory=list)
    negative_since: datetime | None = None
    resolved: bool = False
    escalated_conditions: set = field(default_factory=set)


class EscalationManager:
    def __init__(self, settings: Settings | None = None, clock: Clock | None = None,
                 calendar: BusinessCalendar | None = None, monitor=None):
        self.settings = settings or get_settings()
        self.clock = clock or SystemClock()
        self.calendar = calendar or BusinessCalendar(self.settings)
        self.monitor = monitor
        self.conversations: dict[str, _Conversation] = {}
        self.escalations: list[Escalation] = []
        self.queues: dict[str, list[Escalation]] = {"live_agent": [], "on_call": [], "next_working_day": []}

    def _cfg(self, key, default):
        return self.settings.get(f"sentiment.{key}", default)

    # --------------------------------------------------------------- input
    def observe(self, conversation_id: str, text: str, sentiment: SentimentResult,
                at: datetime | None = None) -> list[Escalation]:
        """Record a customer message and return any escalations it triggers."""
        at = at or self.clock.now()
        conv = self.conversations.setdefault(conversation_id, _Conversation(conversation_id))
        conv.messages.append((at, text, sentiment))
        conv.resolved = False
        if sentiment.is_negative and conv.negative_since is None:
            conv.negative_since = at
        fired: list[Escalation] = []

        for kind in detect_high_risk(text):
            cond = f"HIGH_RISK_{kind.upper()}"
            if cond not in conv.escalated_conditions:
                fired.append(self._escalate(conv, cond, f"High-risk issue detected: {kind.replace('_', ' ')}",
                                            urgent=True, at=at))

        n = int(self._cfg("repeated_negative_count", 3))
        w = int(self._cfg("repeated_negative_window", 5))
        recent = [s for _, _, s in conv.messages[-w:]]
        negatives = sum(1 for s in recent if s.is_negative)
        if negatives >= n and "REPEATED_NEGATIVE" not in conv.escalated_conditions:
            fired.append(self._escalate(conv, "REPEATED_NEGATIVE",
                                        f"{negatives} negative messages in the last {len(recent)}",
                                        urgent=sentiment.label == "urgent", at=at))
        return fired

    def mark_resolved(self, conversation_id: str) -> None:
        conv = self.conversations.get(conversation_id)
        if conv:
            conv.resolved = True
            conv.negative_since = None

    def tick(self, now: datetime | None = None) -> list[Escalation]:
        """Time-based rule: negative conversation unresolved for > 15 minutes."""
        now = now or self.clock.now()
        limit = timedelta(minutes=float(self._cfg("unresolved_negative_minutes", 15)))
        fired = []
        for conv in self.conversations.values():
            if conv.resolved or conv.negative_since is None:
                continue
            if now - conv.negative_since > limit and "UNRESOLVED_NEGATIVE_15M" not in conv.escalated_conditions:
                mins = int((now - conv.negative_since).total_seconds() // 60)
                last = conv.messages[-1][2]
                fired.append(self._escalate(conv, "UNRESOLVED_NEGATIVE_15M",
                                            f"Negative conversation unresolved for {mins} minutes",
                                            urgent=last.label == "urgent", at=now))
        return fired

    # ------------------------------------------------------------- routing
    def route(self, at: datetime, urgent: bool) -> tuple[str, datetime]:
        if self.calendar.is_business_time(at):
            return "live_agent", at
        if urgent:
            return "on_call", at
        return "next_working_day", self.calendar.next_business_start(at)

    def _escalate(self, conv: _Conversation, condition: str, reason: str, urgent: bool, at: datetime) -> Escalation:
        queue, when = self.route(at, urgent)
        last = conv.messages[-1][2]
        esc = Escalation(f"ESC-{next(_ids):05d}", conv.conversation_id, condition, reason, at, queue, when, urgent,
                         self.summarise(conv), last.as_dict())
        conv.escalated_conditions.add(condition)
        self.escalations.append(esc)
        self.queues[queue].append(esc)
        if self.monitor is not None:
            self.monitor.record_event("escalation", {"condition": condition, "queue": queue})
        return esc

    @staticmethod
    def summarise(conv: _Conversation, max_messages: int = 5) -> str:
        msgs = conv.messages[-max_messages:]
        labels = [s.label for _, _, s in conv.messages]
        lines = [f"{len(conv.messages)} customer messages; sentiment trail: {' > '.join(labels[-6:])}."]
        risks = sorted({k for _, t, _ in conv.messages for k in detect_high_risk(t)})
        if risks:
            lines.append(f"High-risk topics: {', '.join(risks)}.")
        for at, text, s in msgs:
            lines.append(f"[{at:%H:%M}] ({s.label}) {mask_text(text)[:160]}")
        return "\n".join(lines)
