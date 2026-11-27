"""Task 3 - unresolved conversations -> structured tickets.
Hidden-evaluation themes: duplicate tickets, unavailable teams, after-hours requests,
runtime changes to SLA conditions.
"""
from datetime import timedelta

from supportbot.clock import FakeClock
from supportbot.core.calendar import BusinessCalendar
from supportbot.tickets.service import TicketService


def svc(settings, when="2026-11-16T10:00"):
    clock = FakeClock(when)
    return TicketService(settings, clock), clock


def test_extracts_structured_fields(settings):
    s, _ = svc(settings)
    r = s.create_from_conversation("conv1", "cust_1001", [
        "Hi, my name is Priya Sharma.",
        "I paid for order ORD-123456 but my course access is not activated yet. I have a screenshot of the payment.",
    ])
    t = r.tickets[0]
    assert t.customer_name == "Priya Sharma" and t.order_id == "ORD-123456"
    assert t.product == "Data Science Bootcamp" and t.category == "course_access"
    assert "not activated" in t.issue and t.evidence and t.contact.get("email")
    assert t.status == "assigned" and t.sla_deadline is not None


def test_requests_missing_mandatory_information(settings):
    s, _ = svc(settings)
    r = s.create_from_conversation("conv2", "unknown_learner", ["My refund has not arrived yet, please help"])
    t = r.tickets[0]
    assert t.status == "pending_info" and set(t.missing_fields) == {"order_id", "contact"}
    assert "order ID" in r.messages[0]
    s.provide_info(t.ticket_id, "Order is ORD-223344, email me at rahul.v@example.com")
    assert t.missing_fields == [] and t.status in ("assigned", "queued")


def test_priority_uses_severity_sentiment_waiting_impact(settings):
    s, clock = svc(settings)
    calm = s.create_from_conversation("a", "cust_1002", ["When will I get the Gen AI Course certificate? Order ORD-223344."]).tickets[0]
    angry = s.create_from_conversation("b", "cust_1005", [
        "I was charged twice for ORD-556677!!! This is the third time I'm asking, still no reply!!"],
        first_message_at=clock.now() - timedelta(hours=20)).tickets[0]
    assert angry.priority_score > calm.priority_score
    assert ["P1", "P2", "P3", "P4"].index(angry.priority) < ["P1", "P2", "P3", "P4"].index(calm.priority)
    assert any("waiting" in r for r in angry.priority_reasons)


def test_sla_rule_minimum_priority(settings):
    s, _ = svc(settings)
    t = s.create_from_conversation("c", "cust_1003", ["Someone hacked my account and changed my password. "
                                                     "Contact lucia.garcia@example.com"]).tickets[0]
    assert t.category == "account_security" and t.priority == "P1"


def test_sla_excludes_weekends_and_holidays(settings):
    cal = BusinessCalendar(settings)
    fri = FakeClock("2026-11-20T16:00").now()          # Friday 16:00
    assert cal.add_business_minutes(fri, 8 * 60).isoformat().startswith("2026-11-23T15:00")
    settings.set("business_calendar.holidays", ["2026-11-23"])   # runtime: Monday becomes a holiday
    assert cal.add_business_minutes(fri, 8 * 60).isoformat().startswith("2026-11-24T15:00")
    assert cal.business_minutes_between(fri, FakeClock("2026-11-24T10:00").now()) == 120 + 60


def test_sla_warning_at_75_percent_then_escalation_on_breach(settings):
    s, clock = svc(settings, "2026-11-16T09:00")
    t = s.create_from_conversation("d", "cust_1002", ["My certificate for ORD-223344 has not arrived yet"]).tickets[0]
    clock.set(BusinessCalendar(settings).add_business_minutes(t.created_at, t.sla_hours * 60 * 0.76))
    ev = s.check_sla()
    assert ev and ev[0]["event"] == "warning" and t.sla_state == "warning"
    assert s.check_sla() == []                       # warning only once
    clock.set(t.sla_deadline + timedelta(minutes=1))
    ev = s.check_sla()
    assert ev[0]["event"] == "breach_escalated"
    assert t.status == "escalated" and t.queue == "escalations"
    assert any(n["type"] == "sla_breach" for n in s.notifications)


def test_runtime_change_to_sla_hours(settings):
    s, clock = svc(settings, "2026-11-16T09:00")
    t = s.create_from_conversation("e", "cust_1002", ["My certificate for ORD-223344 has not arrived yet"]).tickets[0]
    clock.advance(hours=2)
    assert s.check_sla() == []
    settings.set(f"tickets.sla_hours.{t.priority}", 2.5)     # SLA tightened at runtime
    ev = s.check_sla()
    assert ev and ev[0]["event"] == "warning"


def test_routing_by_skill_and_workload(settings):
    s, _ = svc(settings)
    t1 = s.create_from_conversation("f1", "cust_1001", ["I was charged twice for ORD-123456"]).tickets[0]
    t2 = s.create_from_conversation("f2", "cust_1005", ["Payment debited twice for ORD-556677"]).tickets[0]
    assert t1.assigned_to in ("A1", "A4") and t2.assigned_to in ("A1", "A4")
    assert t1.assigned_to != t2.assigned_to          # load balanced across payment agents


def test_unavailable_team_falls_back_then_queues(settings):
    s, _ = svc(settings)
    s.router.set_team_availability("technical", False)
    t = s.create_from_conversation("g1", "cust_1001", ["Power BI Course videos show error ERR-502 and are not loading, ORD-123457"]).tickets[0]
    assert t.assigned_to == "A5"                     # fallback team 'general'
    s.router.set_team_availability("general", False)
    t2 = s.create_from_conversation("g2", "cust_1003", ["SQL Course video error ERR-502, not loading, ORD-334455"]).tickets[0]
    assert t2.status == "queued" and t2.queue == "technical"
    s.router.set_team_availability("technical", True)
    assert t2 in s.rebalance() and t2.assigned_to == "A2"


def test_after_hours_requests(settings):
    s, clock = svc(settings, "2026-11-16T21:30")     # Monday night
    normal = s.create_from_conversation("h1", "cust_1002", ["When will my Gen AI Course certificate be issued? ORD-223344"]).tickets[0]
    assert normal.status == "queued" and normal.queue == "next_business_day"
    assert normal.scheduled_for.isoformat().startswith("2026-11-17T09:00")
    hacked = s.create_from_conversation("h2", "cust_1003", ["My account was hacked and someone changed my password! "
                                                            "lucia.garcia@example.com"]).tickets[0]
    assert hacked.priority == "P1" and hacked.queue == "on_call"
    clock.set("2026-11-17T09:05")
    assert normal in s.rebalance() and normal.assigned_to


def test_duplicate_requests_merged(settings):
    s, clock = svc(settings)
    first = s.create_from_conversation("i1", "cust_1001", ["My course access for ORD-123456 is not activated"]).tickets[0]
    clock.advance(hours=3)
    r = s.create_from_conversation("i2", "cust_1001", ["Still no access to my course, order ORD-123456!"])
    assert r.tickets == [] and r.merged_into == [first] and len(first.duplicates) == 1
    assert len(s.tickets) == 1


def test_related_issues_grouped_across_learners(settings):
    s, _ = svc(settings)
    a = s.create_from_conversation("j1", "cust_1001", ["Power BI Course video error ERR-502, not loading. ORD-123457"]).tickets[0]
    b = s.create_from_conversation("j2", "cust_1003", ["Mi video del curso da error ERR-502, not loading. ORD-334455"]).tickets[0]
    assert a.group_id and a.group_id == b.group_id and b.ticket_id in a.related


def test_unrelated_issues_separated(settings):
    s, _ = svc(settings)
    r = s.create_from_conversation("k", "cust_1001", [
        "I was charged twice for order ORD-123456. Also, my Power BI certificate from ORD-654321 has the wrong name."])
    cats = sorted(t.category for t in r.tickets)
    assert cats == ["certificate", "payment"]
    assert r.tickets[0].siblings == [r.tickets[1].ticket_id]
    assert {t.order_id for t in r.tickets} == {"ORD-123456", "ORD-654321"}


def test_masked_handoff_summary(settings):
    s, _ = svc(settings)
    t = s.create_from_conversation("l", "cust_1001", [
        "I'm Priya Sharma. Charged twice on card 4111 1111 1111 1111 for ORD-123456, call 9876543210"]).tickets[0]
    summary = s.handoff_summary(t)
    assert "4111 1111 1111 1111" not in summary and "9876543210" not in summary
    assert "Priya Sharma" not in summary and "priya.sharma@example.com" not in summary
    assert "ORD-123456" in summary and t.priority in summary
