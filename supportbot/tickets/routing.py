"""Skill-, availability-, workload- and business-hours-aware routing."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from ..config import Settings, get_settings
from ..core.calendar import BusinessCalendar
from .models import Ticket

CATEGORY_SKILL = {"refund": "refund", "payment": "payment", "course_access": "course_access",
                  "certificate": "certificate", "internship": "internship", "technical": "technical",
                  "account_security": "account_security", "general": "general"}


@dataclass
class Agent:
    id: str
    name: str
    skills: list[str]
    languages: list[str] = field(default_factory=lambda: ["en"])
    max_load: int = 5
    available: bool = True
    load: int = 0

    @property
    def utilisation(self) -> float:
        return self.load / self.max_load if self.max_load else 1.0


class Router:
    def __init__(self, settings: Settings | None = None, calendar: BusinessCalendar | None = None):
        self.settings = settings or get_settings()
        self.calendar = calendar or BusinessCalendar(self.settings)
        self.agents: dict[str, Agent] = {}
        self.reload_agents()

    def reload_agents(self) -> None:
        """Re-read agents from config (keeps current workload)."""
        old = self.agents
        self.agents = {}
        for a in self.settings.get("routing.agents", []) or []:
            ag = Agent(a["id"], a["name"], list(a["skills"]), list(a.get("languages", ["en"])),
                       int(a.get("max_load", 5)), bool(a.get("available", True)))
            ag.load = old[ag.id].load if ag.id in old else 0
            self.agents[ag.id] = ag

    def set_availability(self, agent_id: str, available: bool) -> None:
        self.agents[agent_id].available = available

    def set_team_availability(self, skill: str, available: bool) -> None:
        for a in self.agents.values():
            if skill in a.skills:
                a.available = available

    def candidates(self, ticket: Ticket, skill: str) -> list[Agent]:
        pool = [a for a in self.agents.values() if a.available and a.load < a.max_load and skill in a.skills]
        # prefer: language match, then lowest utilisation, then fewest tickets
        return sorted(pool, key=lambda a: (ticket.language not in a.languages, a.utilisation, a.load, a.id))

    def route(self, ticket: Ticket, now: datetime) -> dict:
        """Decide where a ticket goes. Returns a decision dict (no side effects on the ticket)."""
        skill = CATEGORY_SKILL.get(ticket.category, "general")
        if not self.calendar.is_business_time(now):
            if ticket.priority == "P1":
                oc = self.settings.get("routing.on_call", {})
                return {"action": "on_call", "agent": oc.get("id", "ONCALL"), "agent_name": oc.get("name", "On-call"),
                        "reason": "after-hours P1 ticket sent to on-call"}
            return {"action": "scheduled", "scheduled_for": self.calendar.next_business_start(now),
                    "reason": "after business hours; queued for the next business day"}
        cands = self.candidates(ticket, skill)
        if cands:
            a = cands[0]
            return {"action": "assign", "agent": a.id, "agent_name": a.name,
                    "reason": f"skill '{skill}', load {a.load}/{a.max_load}"}
        fallback = self.settings.get("tickets.fallback_team", "general")
        cands = self.candidates(ticket, fallback)
        if cands:
            a = cands[0]
            return {"action": "assign", "agent": a.id, "agent_name": a.name,
                    "reason": f"no available '{skill}' agent; routed to fallback team '{fallback}'"}
        return {"action": "queue", "queue": skill, "reason": f"team '{skill}' unavailable; waiting in queue"}

    def assign(self, agent_id: str) -> None:
        if agent_id in self.agents:
            self.agents[agent_id].load += 1

    def release(self, agent_id: str | None) -> None:
        if agent_id in self.agents and self.agents[agent_id].load > 0:
            self.agents[agent_id].load -= 1
