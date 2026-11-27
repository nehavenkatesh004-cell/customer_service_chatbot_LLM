"""The Nullclass customer-service chatbot - one entry point that wires all six features together.

handle(customer_id, message, session_id, attachment) runs:
  session (Task 6) -> prompt-injection guard -> language detection (Task 6)
  -> entities / corrections / intents (Task 6) -> sentiment + escalation (Task 5)
  -> file analysis (Task 2) -> answers from orders or the RAG knowledge base (Task 4,
  served from the version activated by the KB pipeline, Task 1) -> tickets for
  unresolved conversations (Task 3) -> tone adjustment -> monitoring + masked logs.
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from pathlib import Path

from ..clock import Clock, SystemClock
from ..config import Settings, get_settings
from ..rag.assistant import KnowledgeAssistant
from ..rag.documents import Document, load_knowledge_base
from ..multimodal.analyzer import FileAnalyzer
from ..multimodal.jobs import ProcessingService
from ..multimodal.storage import UploadStore
from ..multilingual.entities import extract_entities
from ..multilingual.intents import (CANONICAL_QUESTION, IntentMatch, detect_intents, is_correction, is_follow_up,
                                   to_english)
from ..multilingual.language import detect_language
from ..multilingual.responses import QUEUE_NAMES, say
from ..multilingual.session import SessionManager
from ..security.access import AccessController, Principal
from ..security.injection import detect_injection
from ..security.masking import get_masked_logger
from ..sentiment.analyzer import SentimentAnalyzer
from ..sentiment.escalation import EscalationManager
from ..sentiment.tone import adjust_tone
from ..tickets.service import TicketService
from .calendar import BusinessCalendar
from .monitoring import Monitor
from .orders import OrderService

log = get_masked_logger("supportbot.chat")
NOT_RESOLVED = ("not resolved", "didn't help", "did not help", "doesn't help", "still not working", "not solved",
                "useless answer", "talk to a human", "nahi hua", "no me ayudó", "ça ne m'aide pas")


@dataclass
class BotReply:
    session_id: str
    text: str
    language: str
    intents: list[str] = field(default_factory=list)
    sentiment: dict = field(default_factory=dict)
    confidence: float = 0.0
    citations: list[dict] = field(default_factory=list)
    escalations: list[dict] = field(default_factory=list)
    tickets: list[str] = field(default_factory=list)
    file_result: dict | None = None
    session_event: str = "continued"
    status: str = "answered"          # answered | clarify | refused | escalated
    entities: dict = field(default_factory=dict)


class SupportChatbot:
    def __init__(self, settings: Settings | None = None, clock: Clock | None = None,
                 documents: list[Document] | None = None, monitor: Monitor | None = None,
                 upload_dir: Path | str | None = None, orders: OrderService | None = None):
        self.settings = settings or get_settings()
        self.clock = clock or SystemClock(self.settings.get("app.timezone"))
        self.monitor = monitor or Monitor(self.settings)
        self.access = AccessController(self.settings, monitor=self.monitor)
        self.orders = orders or OrderService()
        self.calendar = BusinessCalendar(self.settings)
        docs = documents if documents is not None else load_knowledge_base(
            self.settings.path("kb_pipeline.source_dir"), self.settings.path("kb_pipeline.faq_csv"))
        from ..rag.llm import gemini_generator
        self.rag = KnowledgeAssistant(docs, self.settings, self.clock, self.access,
                                      generator=gemini_generator(self.settings))
        self.sentiment = SentimentAnalyzer(float(self.settings.get("sentiment.history_decay", 0.6)),
                                           float(self.settings.get("sentiment.min_confidence", 0.45)))
        self.escalations = EscalationManager(self.settings, self.clock, self.calendar, self.monitor)
        self.sessions = SessionManager(self.settings, self.clock)
        self.tickets = TicketService(self.settings, self.clock, self.orders, calendar=self.calendar,
                                     monitor=self.monitor)
        store = UploadStore(self.settings, self.clock, upload_dir)
        self.files = ProcessingService(FileAnalyzer(self.settings, self.clock, store, orders=self.orders))
        self._history: dict[str, list] = {}
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    # ------------------------------------------------------------ plumbing
    def reload_knowledge(self, documents: list[Document]) -> None:
        """Called by the KB update scheduler after activation or rollback."""
        self.rag.load(documents)

    def _lock_for(self, sid: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(sid, threading.Lock())

    def tick(self) -> dict:
        """Periodic housekeeping: session expiry, time-based escalations, SLA checks, file retention."""
        return {"ended_sessions": self.sessions.sweep(),
                "escalations": [e.as_dict() for e in self.escalations.tick()],
                "sla_events": self.tickets.check_sla(),
                "rebalanced": [t.ticket_id for t in self.tickets.rebalance()],
                "purged_files": self.files.analyzer.store.purge_expired()}

    # ---------------------------------------------------------------- main
    def handle(self, customer_id: str, message: str, session_id: str | None = None,
               attachment: tuple[bytes, str] | None = None) -> BotReply:
        t0 = time.perf_counter()
        session, event = self.sessions.get_or_create(customer_id, session_id)
        with self._lock_for(session.session_id):
            try:
                reply = self._handle(session, event, customer_id, message or "", attachment)
                ok = True
            except Exception as exc:          # never crash the chat; record the failure
                log.exception("chat failure for %s: %s", customer_id, exc)
                reply = BotReply(session.session_id, "Sorry, something went wrong on our side. I've logged it and "
                                 "a support agent can help you.", session.language or "en", status="error")
                ok = False
            self.monitor.record_request((time.perf_counter() - t0) * 1000, ok=ok, confidence=reply.confidence,
                                        escalated=bool(reply.escalations), component="chat")
            return reply

    def _handle(self, session, event, customer_id, message, attachment) -> BotReply:
        cfg = lambda k, d: self.settings.get(f"multilingual.{k}", d)  # noqa: E731
        profile = self.orders.get_customer(customer_id)
        log.info("[%s] customer %s: %s", session.session_id, customer_id, message.replace("\n", " / "))

        # ---- language (supports switching mid-conversation)
        lang_res = detect_language(message, cfg("supported_languages", ["en", "hi", "es", "fr"]))
        if lang_res.confidence >= float(cfg("min_language_confidence", 0.55)):
            session.language = lang_res.language
            session.slots["transliterated"] = lang_res.transliterated
        lang = session.language
        translit = bool(session.slots.get("transliterated"))
        reply = BotReply(session.session_id, "", lang or "en", session_event=event)
        parts: list[str] = []
        if event == "restored" and session.restored_summary and session.history_count == 0:
            parts.append(say("restored", lang or "en", translit, summary=session.restored_summary))

        # ---- prompt injection in the chat message
        inj = detect_injection(message)
        if inj.blocked(self.settings.get("security.injection_block_score", 0.6)):
            reply.status = "refused"
            reply.text = say("injection_refusal", lang or "en", translit)
            self.monitor.record_event("prompt_injection_blocked", {"session": session.session_id})
            session.add("customer", "[blocked message]", lang or "en", self.clock.now())
            session.add("bot", reply.text, lang or "en", self.clock.now())
            return reply

        # ---- entities, corrections and slots
        ents = extract_entities(message)
        reply.entities = ents
        corrected = is_correction(message)
        for key, slot in (("order_id", "order_id"), ("product", "product"), ("date", "date"), ("name", "name")):
            if ents.get(key):
                old = session.slots.get(slot)
                session.slots[slot] = ents[key][-1]
                if corrected and old and old != ents[key][-1]:
                    parts.append(say("correction_ack", lang or "en", translit, field=slot.replace("_", " "),
                                     value=ents[key][-1]))
        if ents.get("order_id"):
            order = self._order(session.slots["order_id"], customer_id)
            if order and not ents.get("product"):
                session.slots["product"] = order["product"]

        # ---- intents (multiple requests, misspellings, follow-ups)
        intents = detect_intents(message, float(cfg("spelling_cutoff", 0.8)))
        min_conf = float(cfg("min_intent_confidence", 0.45))
        if not intents and (ents or corrected or is_follow_up(message)) and session.last_intents():
            # follow-up such as "and ORD-654321?" or "sorry, I meant ..." reuses the previous request
            intents = [IntentMatch(i, 0.6, CANONICAL_QUESTION.get(i, message)) for i in session.last_intents()[:1]]
        pending = session.slots.get("pending_ticket")
        if pending and (ents.get("order_id") or ents.get("email") or ents.get("phone")):
            t = self.tickets.provide_info(pending, message)
            parts.append(f"Thanks - ticket {t.ticket_id} is now {t.status}." if not t.missing_fields
                         else self.tickets.missing_info_prompt(t))
            if not t.missing_fields:
                session.slots.pop("pending_ticket", None)
                reply.tickets.append(t.ticket_id)

        # ---- sentiment + escalation rules
        hist = self._history.setdefault(session.session_id, [])
        s = self.sentiment.analyze(message, hist)
        hist.append(s)
        reply.sentiment = s.as_dict()
        fired = self.escalations.observe(session.session_id, message, s)

        # ---- attachment
        if attachment:
            data, fname = attachment
            fr = self.files.submit(data, fname, customer_id, message)
            reply.file_result = fr.as_dict()
            parts.append(fr.reply)
            if fr.status == "needs_clarification":
                reply.status = "clarify"
            elif fr.status == "rejected":
                reply.status = "refused"
            if fr.status == "ok":
                ex = fr.extracted
                session.slots.setdefault("evidence", []).append(
                    f"{fname}: order {', '.join(ex.get('order_ids') or []) or '-'}, total {ex.get('total_amount')}, "
                    f"errors {', '.join(ex.get('error_codes') or []) or '-'}")
                if ex.get("order_ids") and not session.slots.get("order_id"):
                    session.slots["order_id"] = ex["order_ids"][0]

        # ---- language / intent clarification
        confident_intent = any(m.confidence >= float(cfg("min_intent_confidence", 0.45)) for m in intents)
        unambiguous = lang_res.languages.get(lang_res.language, 0) == 1.0 and confident_intent
        if lang is None and not attachment:
            if lang_res.confidence < float(cfg("min_language_confidence", 0.55)) and not ents and not unambiguous:
                reply.status, reply.text = "clarify", say("clarify_language", "en")
                reply.language = "en"
                self._finish(session, message, reply, [], "en")
                return reply
            lang = lang_res.language if lang_res.confidence > 0 else "en"
            session.language = lang
        lang = lang or "en"
        reply.language = lang
        confident = [m for m in intents if m.confidence >= min_conf]
        if not confident and not attachment and not fired and len(message.split()) >= 3 \
                and not (ents.get("order_id") and not intents):
            # no clear intent: treat it as a general FAQ question for the knowledge base (training dataset)
            confident = [IntentMatch("faq", 0.5, message)]
        if not confident and not attachment and not parts and not fired:
            reply.status, reply.text = "clarify", say("clarify_intent", lang, translit)
            reply.confidence = max((m.confidence for m in intents), default=0.0)
            self._finish(session, message, reply, [], lang)
            return reply

        # ---- answer each request
        answers, confs, unresolved = [], [], False
        for m in confident:
            text, conf, status, cites = self._answer(m, session, customer_id, profile, lang, translit)
            if m.intent == "faq" and (status != "answered" or conf < 0.7):
                # low intent confidence and nothing in the knowledge base: ask instead of refusing
                text, status, conf = say("clarify_intent", lang, translit), "clarify", conf
            answers.append(text)
            confs.append(conf)
            reply.citations += cites
            if status == "clarify" and reply.status == "answered":
                reply.status = "clarify"
            if status in ("refused", "handoff"):
                unresolved = True
                session.slots["refusals"] = session.slots.get("refusals", 0) + (status == "refused")
        if fired and all(m.intent in ("greeting", "thanks") for m in confident):
            answers, confs = [], []          # a high-risk report is not answered with "Hello!"
        reply.intents = [m.intent for m in confident]
        if len(answers) > 1:
            answers = [f"{i}) {a}" for i, a in enumerate(answers, 1)]
        parts += answers

        # ---- escalations and tickets for unresolved conversations
        low = message.lower()
        needs_ticket = bool(fired) or any(p in low for p in NOT_RESOLVED) or session.slots.get("refusals", 0) >= 2 \
            or "human_agent" in reply.intents
        if needs_ticket and not session.slots.get("ticketed"):
            res = self.tickets.create_from_conversation(
                session.session_id, customer_id, [mm for mm in session.context() if mm.role == "customer"]
                + [message], evidence=session.slots.get("evidence"), language=lang)
            session.slots["ticketed"] = True
            session.slots["ticket_ids"] = [t.ticket_id for t in res.tickets + res.merged_into]
            for t in res.tickets:
                reply.tickets.append(t.ticket_id)
                if t.status == "pending_info":
                    session.slots["pending_ticket"] = t.ticket_id
            reply.tickets += [t.ticket_id for t in res.merged_into]
            parts += res.messages
        elif needs_ticket and session.slots.get("ticket_ids"):
            tid = session.slots["ticket_ids"][0]
            t = self.tickets.tickets.get(tid)
            reply.tickets.append(tid)
            if t and t.status == "pending_info":
                parts.append(self.tickets.missing_info_prompt(t))
            else:
                parts.append(say("escalated", lang, translit, queue="support", ref=tid))
        if fired:
            e = fired[0]
            reply.escalations = [x.as_dict() for x in fired]
            reply.status = "escalated"
            ref = reply.tickets[0] if reply.tickets else e.escalation_id
            parts.append(say("escalated", lang, translit, queue=QUEUE_NAMES.get(e.queue, e.queue), ref=ref))
            if e.queue == "next_working_day":
                parts.append(f"(Scheduled for {e.scheduled_for:%a %d %b, %H:%M}.)")
        elif unresolved and reply.tickets:
            parts.append(say("escalated", lang, translit, queue="support", ref=reply.tickets[0]))

        reply.confidence = round(min(confs), 2) if confs else (0.7 if parts else 0.0)
        body = "\n\n".join(p for p in parts if p)
        if not body:
            body = say("clarify_intent", lang, translit)
            reply.status = "clarify"
        reply.text = adjust_tone(body, s.label, "hi-latn" if lang == "hi" and translit else lang)
        self._finish(session, message, reply, reply.intents, lang)
        return reply

    def _finish(self, session, message, reply, intents, lang) -> None:
        now = self.clock.now()
        session.add("customer", message, lang, now, intents)
        session.add("bot", reply.text, lang, now)
        log.info("[%s] bot (%s, conf %.2f): %s", session.session_id, reply.status, reply.confidence,
                 reply.text[:200].replace("\n", " / "))

    def _order(self, order_id, customer_id):
        try:
            order = self.orders.get_order(order_id)
        except ConnectionError:
            return None
        # never reveal another customer's order
        return order if order and order.get("customer_id") == customer_id else None

    def _answer(self, m, session, customer_id, profile, lang, translit):
        intent = m.intent
        if intent in ("greeting", "thanks"):
            if intent == "thanks":
                self.escalations.mark_resolved(session.session_id)
            return say(intent, lang, translit), 0.9, "answered", []
        if intent == "order_status":
            oid = session.slots.get("order_id")
            if not oid:
                return say("need_order_id", lang, translit), 0.8, "clarify", []
            order = self._order(oid, customer_id)
            if not order:
                return say("order_not_found", lang, translit, order_id=oid), 0.8, "clarify", []
            return say("order_status", lang, translit, order_id=oid, product=order["product"],
                       status=order["status"], eta=order["eta"]), 0.95, "answered", []
        if intent in ("human_agent", "account_security", "account_update"):
            return "", 0.8, "handoff", []
        # policy / knowledge questions -> RAG
        question = m.segment if lang == "en" or m.segment in CANONICAL_QUESTION.values() \
            else to_english(m.segment, lang)
        product = None
        if intent in ("certificate", "technical_issue", "course_info", "faq") \
                and not extract_entities(question).get("product"):
            product = session.slots.get("product")
        ans = self.rag.answer(question, principal=Principal(customer_id, "customer"),
                              region=profile.get("region"), product=product)
        # keep chat replies short: drop the internal note about superseded documents
        text = "\n".join(line for line in ans.text.split("\n") if not line.startswith("Note: older"))
        text = text.replace("\n\n\n", "\n\n")
        if ans.status == "answered" and lang != "en":
            text = say("policy_intro", lang, translit) + "\n" + text
        cites = [c.__dict__ for c in ans.citations]
        return text, ans.confidence, ans.status, cites
