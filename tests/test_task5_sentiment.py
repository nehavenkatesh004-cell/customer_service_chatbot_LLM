"""Task 5 - multilingual sentiment + escalation.
Hidden-evaluation themes: sarcasm, calm high-risk complaints, after-hours requests, simulated time changes.
"""
import pytest

from supportbot.clock import FakeClock
from supportbot.core.calendar import BusinessCalendar
from supportbot.sentiment.analyzer import SentimentAnalyzer
from supportbot.sentiment.escalation import EscalationManager, detect_high_risk
from supportbot.sentiment.tone import adjust_tone

A = SentimentAnalyzer()


@pytest.mark.parametrize("msg,label", [
    ("Thank you so much, the issue is resolved!", "positive"),
    ("What is the refund policy?", "neutral"),
    ("My order arrived broken.", "negative"),
    ("This is the third time I am asking, still no refund!!", "frustrated"),
    ("I need this fixed urgently, my phone is not working", "urgent"),
    ("Great, another delay. Just perfect.", "sarcastic"),
    ("Oh wonderful, my order is late again 🙄", "sarcastic"),
    ("Wow, thanks for nothing.", "sarcastic"),
    ("Love how my refund is still pending after 3 weeks", "sarcastic"),
    # multilingual
    ("yeh product bahut kharab hai", "negative"),
    ("mera order abhi tak nahi mila, jaldi karo", "urgent"),
    ("El pedido llegó roto, estoy muy decepcionado", "negative"),
    ("Genial, otra vez retraso", "sarcastic"),
    ("Merci, c'est parfait", "positive"),
    ("Encore un retard, j'en ai marre", "frustrated"),
    ("मेरा ऑर्डर अभी तक नहीं मिला, बहुत परेशान हूँ", "frustrated"),
    ("The product is not good", "negative"),
])
def test_labels(msg, label):
    r = A.analyze(msg)
    assert r.label == label, (msg, r.signals)
    assert 0 < r.confidence <= 1 and abs(sum(r.probabilities.values()) - 1) < 0.01


def test_history_is_considered():
    hist = [A.analyze("My order is late"), A.analyze("Still nothing, this is ridiculous")]
    r = A.analyze("ok", history=hist)
    assert r.label == "neutral" and r.conversation_label == "negative" and r.history_negativity > 0.5


def test_tone_changes_but_policy_text_unchanged():
    policy = "Customers can request a refund within 30 days of delivery. [1]"
    for lang in ("en", "hi", "es", "fr"):
        for label in ("neutral", "negative", "frustrated", "urgent", "sarcastic", "positive"):
            out = adjust_tone(policy, label, lang)
            assert policy in out
    assert adjust_tone(policy, "frustrated") != adjust_tone(policy, "neutral")


@pytest.mark.parametrize("msg,kind", [
    ("Hi, I noticed a login from another device and my password was changed.", "account_compromise"),
    ("Hello. Someone logged in to my account yesterday.", "account_compromise"),
    ("I think I was charged twice for order ORD-10234.", "duplicate_payment"),
    ("Mere paise do baar kat gaye", "duplicate_payment"),
    ("Me cobraron dos veces el pedido", "duplicate_payment"),
    ("I will be contacting my lawyer about this.", "legal_threat"),
    ("Je vais saisir le tribunal", "legal_threat"),
])
def test_calm_high_risk_detected(msg, kind):
    assert kind in detect_high_risk(msg)


def mgr(settings, when):
    clock = FakeClock(when)
    return EscalationManager(settings, clock, BusinessCalendar(settings)), clock


def test_calm_high_risk_escalates_even_if_neutral(settings):
    m, clock = mgr(settings, "2026-11-16T11:00")    # Monday, business hours
    msg = "Hello, I noticed a login from another country on my account. Please check."
    s = A.analyze(msg)
    assert not s.is_negative
    esc = m.observe("c1", msg, s)
    assert len(esc) == 1 and esc[0].condition == "HIGH_RISK_ACCOUNT_COMPROMISE"
    assert esc[0].queue == "live_agent" and esc[0].reason and esc[0].summary


def test_repeated_negative_messages_escalate(settings):
    m, clock = mgr(settings, "2026-11-16T11:00")
    out = []
    for msg in ["My order is late", "Still not delivered", "This is useless"]:
        out += m.observe("c2", msg, A.analyze(msg))
        clock.advance(minutes=1)
    assert [e.condition for e in out] == ["REPEATED_NEGATIVE"]


def test_unresolved_negative_15_minutes_simulated_time(settings):
    m, clock = mgr(settings, "2026-11-16T11:00")
    m.observe("c3", "My parcel arrived damaged", A.analyze("My parcel arrived damaged"))
    clock.advance(minutes=15)
    assert m.tick() == []                     # exactly 15 minutes: not yet "more than 15"
    clock.advance(minutes=1)
    fired = m.tick()
    assert len(fired) == 1 and fired[0].condition == "UNRESOLVED_NEGATIVE_15M"
    assert m.tick() == []                     # recorded once only


def test_resolved_conversation_does_not_escalate(settings):
    m, clock = mgr(settings, "2026-11-16T11:00")
    m.observe("c4", "My parcel arrived damaged", A.analyze("My parcel arrived damaged"))
    clock.advance(minutes=5)
    m.mark_resolved("c4")
    clock.advance(minutes=30)
    assert m.tick() == []


def test_after_hours_urgent_goes_to_on_call(settings):
    m, clock = mgr(settings, "2026-11-16T23:30")   # Monday night
    msg = "Someone hacked my account and is placing orders, urgent!"
    esc = m.observe("c5", msg, A.analyze(msg))[0]
    assert esc.queue == "on_call" and esc.urgent


def test_after_hours_normal_complaint_scheduled_next_working_day(settings):
    m, clock = mgr(settings, "2026-11-20T20:00")   # Friday evening -> Monday 09:00
    for msg in ["Order late", "Still late", "Very bad service"]:
        esc = m.observe("c6", msg, A.analyze(msg))
    assert esc[0].queue == "next_working_day"
    assert esc[0].scheduled_for.isoformat().startswith("2026-11-23T09:00")


def test_next_working_day_skips_holiday_runtime_change(settings):
    settings.set("business_calendar.holidays", ["2026-11-23"])   # runtime change
    m, clock = mgr(settings, "2026-11-20T20:00")
    for msg in ["Order late", "Still late", "Very bad service"]:
        esc = m.observe("c7", msg, A.analyze(msg))
    assert esc[0].scheduled_for.isoformat().startswith("2026-11-24T09:00")


def test_escalation_record_fields_and_masking(settings):
    m, clock = mgr(settings, "2026-11-16T11:00")
    msg = "I was charged twice on card 4111 1111 1111 1111, call me on 9876543210"
    esc = m.observe("c8", msg, A.analyze(msg))[0]
    d = esc.as_dict()
    for key in ("reason", "condition", "summary", "triggered_at", "queue"):
        assert d[key]
    assert "4111 1111 1111 1111" not in esc.summary and "9876543210" not in esc.summary
