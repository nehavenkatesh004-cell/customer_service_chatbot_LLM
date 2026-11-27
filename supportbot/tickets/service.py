"""Task 3 - unresolved conversation -> structured support ticket.

create_from_conversation():
  1. split the conversation into separate issues (unrelated issues -> separate tickets)
  2. extract customer, order, product, issue, evidence and contact details
  3. ask for missing mandatory information (ticket waits in pending_info)
  4. detect duplicates (same customer + same issue) and group related issues
     (different customers, same product/error) into an incident group
  5. calculate priority (severity, sentiment, waiting time, impact, SLA rules)
  6. compute the SLA deadline in business time and route the ticket
check_sla(): 75 % warning and automatic escalation on breach; re-reads the
config each time, so runtime changes to SLA hours, holidays or weekends apply.
"""
from __future__ import annotations

import itertools
import re
from dataclasses import dataclass
from datetime import datetime, timedelta

from ..clock import Clock, SystemClock
from ..config import Settings, get_settings
from ..core.calendar import BusinessCalendar
from ..core.orders import OrderService
from ..core.text import similarity
from ..multilingual.entities import extract_entities
from ..security.masking import mask_name, mask_text
from ..sentiment.analyzer import SentimentAnalyzer
from ..sentiment.escalation import detect_high_risk
from .models import PRIORITIES, Ticket
from .routing import Router

CATEGORY_WORDS = {
    "account_security": ["hacked", "unauthorised", "unauthorized", "password", "login from", "compromised",
                         "someone logged", "account was"],
    "payment": ["charged", "payment", "debited", "deducted", "twice", "double", "transaction", "upi", "card",
                "emi", "cobrado", "paiement", "paise kat", "paypal"],
    "course_access": ["access", "not activated", "can't open", "cannot open", "locked", "err-403", "enrolled",
                      "dashboard", "acceso", "accès"],
    "refund": ["refund", "money back", "cancel", "reembolso", "remboursement", "paisa wapas"],
    "certificate": ["certificate", "certification", "certificado", "certificat"],
    "internship": ["internship", "intern", "mentor", "submission", "stage", "prácticas"],
    "technical": ["error", "not working", "not loading", "video", "crash", "bug", "err-502", "buffering",
                  "login issue", "can't login"],
}
SENTIMENT_SCORE = {"urgent": 1.0, "frustrated": 0.8, "sarcastic": 0.7, "negative": 0.6, "neutral": 0.2, "positive": 0.0}
TIER_IMPACT = {"vip": 0.7, "premium": 0.5, "standard": 0.2}
WIDE_IMPACT = re.compile(r"\b(all (my )?(orders|courses)|many (learners|students|customers)|everyone|whole (batch|class|team)|"
                         r"multiple (orders|courses)|several (courses|learners)|every (course|video))\b", re.IGNORECASE)
EVIDENCE = re.compile(r"\b(screenshot|photo|picture|image|invoice|receipt|attached|attachment)\b", re.IGNORECASE)
_ids = itertools.count(1)
_groups = itertools.count(1)


def classify(text: str) -> str:
    low = text.lower()
    best, score = "general", 0
    for cat, words in CATEGORY_WORDS.items():
        s = sum(1 for w in words if w in low)
        if s > score:
            best, score = cat, s
    return best


@dataclass
class TicketResult:
    tickets: list[Ticket]
    merged_into: list[Ticket]
    messages: list[str]


class TicketService:
    def __init__(self, settings: Settings | None = None, clock: Clock | None = None,
                 orders: OrderService | None = None, router: Router | None = None,
                 calendar: BusinessCalendar | None = None, monitor=None):
        self.settings = settings or get_settings()
        self.clock = clock or SystemClock()
        self.calendar = calendar or BusinessCalendar(self.settings)
        self.router = router or Router(self.settings, self.calendar)
        self.orders = orders or OrderService()
        self.monitor = monitor
        self.tickets: dict[str, Ticket] = {}
        self.queues: dict[str, list[str]] = {}
        self.sentiment = SentimentAnalyzer()
        self.notifications: list[dict] = []

    def _cfg(self, key, default=None):
        return self.settings.get(f"tickets.{key}", default)

    # ------------------------------------------------------------ creation
    def create_from_conversation(self, conversation_id: str, customer_id: str, messages: list,
                                 evidence: list[str] | None = None, language: str = "en",
                                 first_message_at: datetime | None = None) -> TicketResult:
        now = self.clock.now()
        texts = [m if isinstance(m, str) else m.text for m in messages
                 if isinstance(m, str) or getattr(m, "role", "customer") == "customer"]
        profile = self.orders.get_customer(customer_id)
        issues = self._split_issues(texts)
        created, merged, prompts = [], [], []
        for issue_text, issue_msgs in issues:
            t = self._build(conversation_id, customer_id, profile, issue_text, issue_msgs, texts, evidence or [],
                            language, first_message_at or now, now)
            dup = self._find_duplicate(t)
            if dup:
                dup.duplicates.append(f"{conversation_id}:{now.isoformat(timespec='minutes')}")
                dup.note(now, "duplicate_request_merged", conversation=conversation_id, text=mask_text(issue_text[:120]))
                for e in t.evidence:
                    if e not in dup.evidence:
                        dup.evidence.append(e)
                merged.append(dup)
                prompts.append(f"This looks like the same issue as ticket {dup.ticket_id}; I've added your new "
                               f"details to it instead of opening a duplicate.")
                continue
            self.tickets[t.ticket_id] = t
            self._group_related(t)
            if t.missing_fields:
                t.status = "pending_info"
                prompts.append(self.missing_info_prompt(t))
            else:
                self._prioritise_and_route(t, now)
            created.append(t)
        if len(created) > 1:
            for t in created:
                t.siblings = [o.ticket_id for o in created if o is not t]
        return TicketResult(created, merged, prompts)

    def _split_issues(self, texts: list[str]) -> list[tuple[str, list[str]]]:
        """Group sentences by category; different categories become separate tickets."""
        buckets: dict[str, list[str]] = {}
        for text in texts:
            parts = re.split(r"(?<=[.!?])\s+|\s+(?:also|and also|another (?:thing|issue|problem)|separately)[,:]?\s+",
                             text, flags=re.IGNORECASE)
            for part in parts:
                part = part.strip()
                if not part:
                    continue
                cat = classify(part)
                if EVIDENCE.search(part) and len(part.split()) <= 14:
                    cat = "general"          # "I have a screenshot of the payment" is evidence, not a new issue
                buckets.setdefault(cat, []).append(part)
        if len(buckets) > 1 and "general" in buckets:
            general = buckets.pop("general")       # small talk / details attach to the first real issue
            first = next(iter(buckets))
            buckets[first] = general + buckets[first]
        return [(" ".join(v), v) for v in buckets.values()] or [(" ".join(texts), texts)]

    def _build(self, conv_id, customer_id, profile, issue_text, issue_msgs, all_texts, evidence, language,
               first_at, now) -> Ticket:
        ents_issue = extract_entities(issue_text)
        ents_all = extract_entities(" ".join(all_texts))
        order_id = (ents_issue.get("order_id") or ents_all.get("order_id") or [None])[-1]
        if order_id:
            order_id = order_id.upper() if "-" in order_id else order_id.upper().replace("ORD", "ORD-")
        order = None
        try:
            order = self.orders.get_order(order_id)
        except ConnectionError:
            order = None
        # the product mentioned in this issue wins, then the product on the order, then anything in the chat
        product = (ents_issue.get("product") or [order["product"] if order else None])[0] \
            or (ents_all.get("product") or [None])[0]
        name = (ents_all.get("name") or [profile.get("name")])[-1]
        contact = {"email": (ents_all.get("email") or [profile.get("email")])[-1],
                   "phone": (ents_all.get("phone") or [profile.get("phone")])[-1]}
        contact = {k: v for k, v in contact.items() if v}
        category = classify(issue_text)
        sent = self.sentiment.analyze(issue_text)
        risks = detect_high_risk(" ".join(all_texts))      # legal threats apply to the whole conversation
        issue_risks = detect_high_risk(issue_text)          # other high-risk flags only to their own issue
        ev = list(evidence)
        if re.search(r"\b(screenshot|photo|picture|image|invoice|receipt|attached)\b", issue_text, re.IGNORECASE) \
                and not ev:
            ev.append("customer mentioned evidence (not yet uploaded)")
        t = Ticket(f"T-{next(_ids):05d}", conv_id, now, customer_id, name, contact, order_id, product, category,
                   issue_text.strip(), ev, (profile.get("tier") or "standard").lower(), sent.label, first_at,
                   "legal_threat" in risks, language=language, high_risk=bool(issue_risks) or "legal_threat" in risks,
                   error_codes=ents_issue.get("error_code", []))
        t.missing_fields = self._missing(t)
        t.note(now, "created", category=category)
        return t

    def _missing(self, t: Ticket) -> list[str]:
        missing = []
        for f in self._cfg("mandatory_fields", ["customer", "issue", "contact"]):
            if f == "customer" and not (t.customer_name or t.customer_id):
                missing.append("customer")
            elif f == "issue" and len(t.issue.split()) < 3:
                missing.append("issue")
            elif f == "contact" and not t.contact:
                missing.append("contact")
        if t.category in self._cfg("order_required_categories", []) and not t.order_id:
            missing.append("order_id")
        return missing

    @staticmethod
    def missing_info_prompt(t: Ticket) -> str:
        labels = {"order_id": "your order ID (e.g. ORD-123456)", "contact": "an email or phone number we can reach you on",
                  "customer": "your name", "issue": "a short description of the problem"}
        need = ", ".join(labels.get(f, f) for f in t.missing_fields)
        return f"To create your support ticket {t.ticket_id} I still need: {need}."

    def provide_info(self, ticket_id: str, text: str) -> Ticket:
        now = self.clock.now()
        t = self.tickets[ticket_id]
        ents = extract_entities(text)
        if ents.get("order_id"):
            t.order_id = ents["order_id"][-1].upper()
            order = self.orders.get_order(t.order_id)
            if order and not t.product:
                t.product = order["product"]
        if ents.get("email"):
            t.contact["email"] = ents["email"][-1]
        if ents.get("phone"):
            t.contact["phone"] = ents["phone"][-1]
        if ents.get("name"):
            t.customer_name = ents["name"][-1]
        if "issue" in t.missing_fields and len(text.split()) >= 3:
            t.issue = (t.issue + " " + text).strip()
        t.missing_fields = self._missing(t)
        t.note(now, "info_provided", remaining=list(t.missing_fields))
        if not t.missing_fields and t.status == "pending_info":
            self._prioritise_and_route(t, now)
        return t

    # ----------------------------------------------------- duplicates/groups
    def _active(self) -> list[Ticket]:
        return [t for t in self.tickets.values() if t.status not in ("resolved", "merged")]

    def _find_duplicate(self, t: Ticket) -> Ticket | None:
        window = timedelta(hours=float(self._cfg("duplicate_window_hours", 72)))
        thr = float(self._cfg("duplicate_similarity", 0.5))
        for o in self._active():
            if o.customer_id != t.customer_id or t.created_at - o.created_at > window:
                continue
            same_order = t.order_id and o.order_id and t.order_id == o.order_id
            if o.category == t.category and (same_order or similarity(o.issue, t.issue) >= thr):
                return o
        return None

    def _group_related(self, t: Ticket) -> None:
        window = timedelta(hours=float(self._cfg("duplicate_window_hours", 72)))
        for o in self._active():
            if o is t or o.customer_id == t.customer_id or t.created_at - o.created_at > window:
                continue
            same_error = set(t.error_codes) & set(o.error_codes)
            same_product_issue = t.product and t.product == o.product and t.category == o.category \
                and t.category != "general"
            if same_error or same_product_issue:
                gid = o.group_id or f"INC-{next(_groups):04d}"
                o.group_id = t.group_id = gid
                for x, y in ((o, t), (t, o)):
                    if y.ticket_id not in x.related:
                        x.related.append(y.ticket_id)

    def group_members(self, group_id: str) -> list[Ticket]:
        return [t for t in self.tickets.values() if t.group_id == group_id]

    # ---------------------------------------------------- priority + SLA
    def compute_priority(self, t: Ticket, now: datetime) -> tuple[str, float, list[str]]:
        w = self._cfg("priority_weights", {})
        sev = float((self._cfg("severity", {}) or {}).get(t.category, 0.3))
        if t.legal_threat:
            sev = 1.0
        sentiment = SENTIMENT_SCORE.get(t.sentiment, 0.2)
        waited_h = max(0.0, (now - (t.waiting_since or t.created_at)).total_seconds() / 3600)
        waiting = min(1.0, waited_h / 24)
        impact = TIER_IMPACT.get(t.tier, 0.2)
        order = None
        try:
            order = self.orders.get_order(t.order_id)
        except ConnectionError:
            pass
        if order and order.get("amount", 0) >= (5000 if order.get("currency") == "INR" else 100):   # bootcamp-level purchase
            impact += 0.15
        if WIDE_IMPACT.search(t.issue):
            impact += 0.3
        if t.group_id:
            impact += 0.1 * (len(self.group_members(t.group_id)) - 1)
        impact = min(1.0, impact)
        score = (w.get("severity", 0.4) * sev + w.get("sentiment", 0.2) * sentiment
                 + w.get("waiting", 0.15) * waiting + w.get("impact", 0.25) * impact)
        th = self._cfg("priority_thresholds", {"P1": 0.75, "P2": 0.55, "P3": 0.35})
        prio = "P1" if score >= th["P1"] else "P2" if score >= th["P2"] else "P3" if score >= th["P3"] else "P4"
        reasons = [f"severity {sev:.2f} ({t.category})", f"sentiment {t.sentiment}", f"waiting {waited_h:.1f}h",
                   f"impact {impact:.2f} (tier {t.tier})", f"score {score:.2f} -> {prio}"]
        for rule in self._cfg("sla_rules", []) or []:
            cond = rule.get("when", {})
            if all(str(getattr(t, k, None)).lower() == str(v).lower() for k, v in cond.items()):
                floor = rule["min_priority"]
                if PRIORITIES.index(floor) < PRIORITIES.index(prio):
                    reasons.append(f"SLA rule {cond} raises priority {prio} -> {floor}")
                    prio = floor
        return prio, round(score, 3), reasons

    def _set_sla(self, t: Ticket) -> None:
        hours = float((self._cfg("sla_hours", {}) or {}).get(t.priority, 40))
        t.sla_hours = hours
        t.sla_deadline = self.calendar.add_business_minutes(t.created_at, hours * 60)

    def _prioritise_and_route(self, t: Ticket, now: datetime) -> None:
        t.priority, t.priority_score, t.priority_reasons = self.compute_priority(t, now)
        self._set_sla(t)
        self._route(t, now)

    def _route(self, t: Ticket, now: datetime) -> None:
        d = self.router.route(t, now)
        if d["action"] in ("assign", "on_call"):
            t.assigned_to = d["agent"]
            t.status = "assigned"
            t.queue = None if d["action"] == "assign" else "on_call"
            self.router.assign(d["agent"])
        elif d["action"] == "scheduled":
            t.status, t.queue, t.scheduled_for = "queued", "next_business_day", d["scheduled_for"]
            self.queues.setdefault("next_business_day", []).append(t.ticket_id)
        else:
            t.status, t.queue = "queued", d["queue"]
            self.queues.setdefault(d["queue"], []).append(t.ticket_id)
        t.note(now, "routed", **{k: (v.isoformat(timespec="minutes") if isinstance(v, datetime) else v)
                                 for k, v in d.items()})

    def rebalance(self) -> list[Ticket]:
        """Assign queued tickets once agents/teams become available or business hours start."""
        now = self.clock.now()
        moved = []
        for qname, ids in list(self.queues.items()):
            for tid in list(ids):
                t = self.tickets[tid]
                if t.status != "queued":
                    ids.remove(tid)
                    continue
                if qname == "next_business_day" and t.scheduled_for and now < t.scheduled_for:
                    continue
                d = self.router.route(t, now)
                if d["action"] in ("assign", "on_call"):
                    ids.remove(tid)
                    self._route(t, now)
                    moved.append(t)
        return moved

    def check_sla(self) -> list[dict]:
        """Run periodically. Recomputes with the *current* config, warns at 75 %, escalates on breach."""
        now = self.clock.now()
        events = []
        ratio = float(self._cfg("sla_warning_ratio", 0.75))
        for t in self._active():
            if t.status == "pending_info" or not t.priority:
                continue
            self._set_sla(t)                             # runtime config changes take effect here
            allowed = t.sla_hours * 60
            used = self.calendar.business_minutes_between(t.created_at, now)
            t.sla_consumed = round(used / allowed, 3) if allowed else 1.0
            if t.sla_consumed >= 1.0 and t.sla_state != "breached":
                t.sla_state = "breached"
                self.router.release(t.assigned_to)
                team = self._cfg("escalation_team", "escalations")
                t.status, t.queue, t.assigned_to = "escalated", team, None
                if PRIORITIES.index(t.priority) > 0:
                    t.priority = PRIORITIES[PRIORITIES.index(t.priority) - 1]
                t.note(now, "sla_breached_escalated", team=team)
                events.append({"ticket": t.ticket_id, "event": "breach_escalated", "team": team})
                self.notifications.append({"to": team, "ticket": t.ticket_id, "type": "sla_breach",
                                           "summary": self.handoff_summary(t)})
                if self.monitor:
                    self.monitor.record_event("sla_breach", {"ticket": t.ticket_id})
            elif ratio <= t.sla_consumed < 1.0 and t.sla_state == "ok":
                t.sla_state = "warning"
                t.note(now, "sla_warning", consumed=t.sla_consumed)
                events.append({"ticket": t.ticket_id, "event": "warning", "consumed": t.sla_consumed})
                self.notifications.append({"to": t.assigned_to or t.queue, "ticket": t.ticket_id, "type": "sla_warning"})
        return events

    def resolve(self, ticket_id: str) -> None:
        t = self.tickets[ticket_id]
        self.router.release(t.assigned_to)
        t.status = "resolved"
        t.note(self.clock.now(), "resolved")

    # ------------------------------------------------------------- handoff
    @staticmethod
    def _mask_person(text: str, name: str | None) -> str:
        if not name:
            return text
        text = text.replace(name, mask_name(name))
        for part in name.split():
            if len(part) > 2:
                text = re.sub(rf"\b{re.escape(part)}\b", mask_name(part), text)
        return text

    def handoff_summary(self, t: Ticket) -> str:
        now = self.clock.now()
        waited = (now - (t.waiting_since or t.created_at)).total_seconds() / 3600
        contact = ", ".join(mask_text(v) for v in t.contact.values()) or "missing"
        lines = [
            f"Ticket {t.ticket_id} | {t.priority} | {t.category} | status {t.status}",
            f"Customer: {mask_name(t.customer_name) or t.customer_id} (tier {t.tier}) | Contact: {contact}",
            f"Order: {t.order_id or 'not provided'} | Product: {t.product or 'unknown'}",
            f"Issue: {self._mask_person(mask_text(t.issue), t.customer_name)[:300]}",
            f"Evidence: {mask_text('; '.join(t.evidence)) or 'none'}",
            f"Sentiment: {t.sentiment} | Waiting: {waited:.1f}h | SLA due: "
            f"{t.sla_deadline.isoformat(timespec='minutes') if t.sla_deadline else 'n/a'} ({t.sla_state})",
            f"Priority reasons: {'; '.join(t.priority_reasons)}",
        ]
        if t.group_id:
            lines.append(f"Incident group {t.group_id} with {', '.join(t.related)}")
        if t.duplicates:
            lines.append(f"Customer followed up {len(t.duplicates)} more time(s) about this issue")
        if t.siblings:
            lines.append(f"Other issues from the same conversation: {', '.join(t.siblings)}")
        return "\n".join(lines)
