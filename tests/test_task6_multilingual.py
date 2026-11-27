"""Task 6 - multilingual conversations, sessions and context.
Hidden-evaluation themes: unseen multilingual conversations, ambiguous follow-ups and
simulated session expiry.
"""
import threading

import pytest

from supportbot.clock import FakeClock
from supportbot.core.chatbot import SupportChatbot
from supportbot.multilingual.entities import extract_entities, protect, restore
from supportbot.multilingual.intents import correct_spelling, detect_intents, is_correction
from supportbot.multilingual.language import detect_language


@pytest.fixture
def bot(settings, docs, tmp_path):
    clock = FakeClock("2026-11-16T11:00")
    return SupportChatbot(settings, clock, docs, upload_dir=tmp_path / "u"), clock


@pytest.mark.parametrize("text,lang,translit", [
    ("Where is my order?", "en", False),
    ("मेरा ऑर्डर कहाँ है?", "hi", False),
    ("mera order kahan hai bhai", "hi", True),
    ("¿Dónde está mi pedido?", "es", False),
    ("Où est ma commande ?", "fr", False),
])
def test_language_detection(text, lang, translit):
    r = detect_language(text)
    assert r.language == lang and r.transliterated == translit and r.confidence >= 0.55


def test_mixed_language_message_detected():
    r = detect_language("Hi, mera refund kab milega? I ordered last week")
    assert r.mixed and set(r.languages) >= {"en", "hi"}


def test_low_confidence_language():
    assert detect_language("ok").confidence < 0.55
    assert detect_language("ORD-123456").confidence < 0.55


def test_entities_preserved_through_processing():
    text = "My name is Priya Sharma, ordr ORD-123456 for NC-DSB-01 on 03/11/2026 hasnt activted"
    safe, mapping = protect(text)
    assert "ORD-123456" not in safe and "Priya Sharma" not in safe
    assert restore(safe, mapping) == text
    fixed, fixes = correct_spelling(text)
    for keep in ("ORD-123456", "NC-DSB-01", "03/11/2026", "Priya Sharma"):
        assert keep in fixed
    ents = extract_entities(text)
    assert ents["order_id"] == ["ORD-123456"] and ents["product_code"] == ["NC-DSB-01"]
    assert ents["name"] == ["Priya Sharma"] and ents["date"] == ["03/11/2026"]


@pytest.mark.parametrize("text,intent", [
    ("I want a refnd", "refund"),
    ("plz cancle my ordr", "refund"),
    ("how do i get my certifcate", "certificate"),
    ("do you have intership", "internship"),
    ("paisa wapas chahiye", "refund"),
    ("mera order kab aayega", "order_status"),
    ("quiero cancelar mi pedido", "refund"),
    ("je veux annuler ma commande", "refund"),
    ("je veux un remboursement", "refund"),
    ("मुझे रिफंड चाहिए", "refund"),
    ("EMI milega kya?", "emi"),
])
def test_intents_with_spelling_and_transliteration(text, intent):
    assert detect_intents(text)[0].intent == intent


def test_multiple_requests_in_one_message():
    found = [m.intent for m in detect_intents("Where is my order ORD-123456 and also I want a refund for ORD-123457")]
    assert found == ["order_status", "refund"]
    found = [m.intent for m in detect_intents("Quiero un reembolso y también el certificado")]
    assert found == ["refund", "certificate"]
    found = [m.intent for m in detect_intents("Do you guys provide internship and also do you offer EMI payments?")]
    assert found == ["internship", "emi"]


def test_correction_detection():
    assert is_correction("sorry, I meant ORD-654321")
    assert is_correction("perdón, quise decir ORD-654321")
    assert is_correction("pardon, je voulais dire ORD-654321")
    assert is_correction("nahi, galti se likha, ORD-654321 hai")


def test_chat_preserves_ids_and_answers_in_customer_language(bot):
    b, _ = bot
    r = b.handle("cust_1004", "Où est ma commande ORD-445566 ?")
    assert r.language == "fr" and "ORD-445566" in r.text and "Commande" in r.text
    r = b.handle("cust_1002", "मेरा ऑर्डर ORD-223344 कहाँ है?")
    assert r.language == "hi" and "ORD-223344" in r.text and "ऑर्डर" in r.text
    r = b.handle("cust_1003", "¿Cuántos días tengo para pedir un reembolso?")
    assert r.language == "es" and "14 days" in r.text and r.citations


def test_language_switching_within_conversation(bot):
    b, _ = bot
    r1 = b.handle("cust_1001", "Where is my order ORD-123456?")
    r2 = b.handle("cust_1001", "¿Y cuándo llega mi pedido?", r1.session_id)
    r3 = b.handle("cust_1001", "mera order kab aayega?", r1.session_id)
    assert (r1.language, r2.language, r3.language) == ("en", "es", "hi")
    assert "ORD-123456" in r2.text and "ORD-123456" in r3.text    # context kept across the switch


def test_corrected_information_updates_context(bot):
    b, _ = bot
    r1 = b.handle("cust_1001", "Where is my order ORD-123456?")
    r2 = b.handle("cust_1001", "sorry, I meant ORD-654321", r1.session_id)
    assert "ORD-654321" in r2.text and "updated" in r2.text and "Power BI Course" in r2.text
    assert b.sessions.get(r1.session_id).slots["order_id"] == "ORD-654321"


def test_ambiguous_follow_up_resolved_from_context(bot):
    b, _ = bot
    r1 = b.handle("cust_1001", "Where is my order ORD-654321?")
    r2 = b.handle("cust_1001", "how do I get the certificate for it?", r1.session_id)
    assert "70%" in r2.text                         # Power BI Course from the order in context
    r3 = b.handle("cust_1001", "and ORD-123456?", r1.session_id)
    assert "capstone" in r3.text                    # same question, now for the Data Science Bootcamp order
    r4 = b.handle("cust_1001", "where is it?", r1.session_id)
    assert "ORD-123456" in r4.text and "access active" in r4.text


def test_ambiguous_follow_up_without_context_asks(bot):
    b, _ = bot
    r = b.handle("cust_1005", "what about the other one?")
    assert r.status == "clarify"
    r = b.handle("cust_1005", "ok")
    assert r.status == "clarify"


def test_low_intent_confidence_asks_for_clarification(bot):
    b, _ = bot
    r = b.handle("cust_1001", "umm that thing from before")
    assert r.status == "clarify" and "more" in r.text


def test_context_holds_at_least_10_messages(bot):
    b, _ = bot
    r = b.handle("cust_1001", "Where is my order ORD-123456?")
    for i in range(12):
        b.handle("cust_1001", f"thanks {i}", r.session_id)
    s = b.sessions.get(r.session_id)
    assert len(s.context()) >= 10 and s.history_count == 26


def test_simultaneous_sessions_are_isolated(bot):
    b, _ = bot
    results = {}

    def run(cust, msg, follow_up):
        r = b.handle(cust, msg)
        results[cust] = (r, b.handle(cust, follow_up, r.session_id))

    threads = [threading.Thread(target=run, args=("cust_1001", "Where is my order ORD-123456?", "where is it?")),
               threading.Thread(target=run, args=("cust_1002", "mera order ORD-223344 kahan hai?", "woh kab aayega?")),
               threading.Thread(target=run, args=("cust_1003", "¿Dónde está mi pedido ORD-334455?", "¿y cuándo llega?"))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert "ORD-123456" in results["cust_1001"][1].text and "ORD-223344" not in results["cust_1001"][1].text
    assert "ORD-223344" in results["cust_1002"][1].text and results["cust_1002"][1].language == "hi"
    assert "ORD-334455" in results["cust_1003"][1].text
    ids = {r[0].session_id for r in results.values()}
    assert len(ids) == 3


def test_other_customers_order_not_revealed(bot):
    b, _ = bot
    r = b.handle("cust_1005", "Where is my order ORD-123456?")      # belongs to cust_1001
    assert "Data Science" not in r.text and "couldn't find" in r.text


def test_session_cannot_be_hijacked(bot):
    b, _ = bot
    r = b.handle("cust_1001", "Where is my order ORD-123456?")
    with pytest.raises(PermissionError):
        b.sessions.get_or_create("cust_1002", r.session_id)


def test_session_ends_after_30_minutes_inactivity(bot):
    b, clock = bot
    r = b.handle("cust_1001", "Where is my order ORD-123456?")
    clock.advance(minutes=29)
    assert b.handle("cust_1001", "thanks", r.session_id).session_event == "continued"
    clock.advance(minutes=30)
    b.tick()
    assert b.sessions.get(r.session_id).status == "ended"


def test_return_within_24h_restores_summary(bot):
    b, clock = bot
    r = b.handle("cust_1001", "Where is my order ORD-123456?")
    clock.advance(hours=5)
    r2 = b.handle("cust_1001", "hello")
    assert r2.session_event == "restored" and r2.session_id != r.session_id
    assert "ORD-123456" in r2.text and "Welcome back" in r2.text
    r3 = b.handle("cust_1001", "where is it?", r2.session_id)
    assert "ORD-123456" in r3.text                       # restored slots usable


def test_return_after_24h_starts_new_session(bot):
    b, clock = bot
    b.handle("cust_1001", "Where is my order ORD-123456?")
    clock.advance(hours=25)
    r2 = b.handle("cust_1001", "hello")
    assert r2.session_event == "expired_new" and "ORD-123456" not in r2.text


def test_session_timings_configurable(bot, settings):
    b, clock = bot
    settings.set("multilingual.inactivity_timeout_minutes", 5)
    settings.set("multilingual.restore_within_hours", 1)
    r = b.handle("cust_1001", "Where is my order ORD-123456?")
    clock.advance(minutes=6)
    assert b.handle("cust_1001", "hello").session_event == "restored"
    clock.advance(hours=2)
    assert b.handle("cust_1001", "hello").session_event == "expired_new"
