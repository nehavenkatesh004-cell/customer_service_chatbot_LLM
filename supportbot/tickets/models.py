"""Ticket data model."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

PRIORITIES = ["P1", "P2", "P3", "P4"]


@dataclass
class Ticket:
    ticket_id: str
    conversation_id: str
    created_at: datetime
    customer_id: str
    customer_name: str | None
    contact: dict                       # {"email": ..., "phone": ...}
    order_id: str | None
    product: str | None
    category: str
    issue: str
    evidence: list[str] = field(default_factory=list)
    tier: str = "standard"
    sentiment: str = "neutral"
    waiting_since: datetime | None = None
    legal_threat: bool = False
    high_risk: bool = False
    status: str = "open"                # pending_info | open | assigned | queued | escalated | resolved | merged
    missing_fields: list[str] = field(default_factory=list)
    priority: str = "P4"
    priority_score: float = 0.0
    priority_reasons: list[str] = field(default_factory=list)
    sla_hours: float = 0.0
    sla_deadline: datetime | None = None
    sla_state: str = "ok"               # ok | warning | breached
    sla_consumed: float = 0.0
    assigned_to: str | None = None
    queue: str | None = None
    scheduled_for: datetime | None = None
    group_id: str | None = None
    related: list[str] = field(default_factory=list)
    duplicates: list[str] = field(default_factory=list)
    siblings: list[str] = field(default_factory=list)
    error_codes: list[str] = field(default_factory=list)
    language: str = "en"
    log: list[dict] = field(default_factory=list)

    def note(self, at: datetime, event: str, **data) -> None:
        self.log.append({"at": at.isoformat(timespec="minutes"), "event": event, **data})

    def as_dict(self) -> dict:
        d = {}
        for k, v in self.__dict__.items():
            d[k] = v.isoformat(timespec="minutes") if isinstance(v, datetime) else v
        return d
