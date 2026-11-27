"""Task 2 - screenshots, invoices, PDFs, product images.
Hidden-evaluation themes: blurred images, mismatched invoices, delayed processing,
expired files and prompt-injection attempts.
"""
import logging
import time

import pytest

from supportbot.clock import FakeClock
from supportbot.multimodal import samples
from supportbot.multimodal.analyzer import FileAnalyzer
from supportbot.multimodal.extract import extract_fields
from supportbot.multimodal.jobs import ProcessingService
from supportbot.multimodal.ocr import TesseractOCR
from supportbot.multimodal.storage import FileExpired, UploadStore

pytestmark = pytest.mark.skipif(not TesseractOCR.available(), reason="tesseract not installed")


@pytest.fixture
def fa(settings, tmp_path):
    clock = FakeClock("2026-11-16T10:00")
    return FileAnalyzer(settings, clock, UploadStore(settings, clock, tmp_path / "uploads"))


def test_clear_invoice_fields_extracted_and_matched(fa):
    r = fa.analyze_upload(samples.invoice_image(), "invoice.png", "cust_1001",
                          "My order ORD-123456 cost Rs 9,999 and has a problem")
    assert r.status == "ok"
    e = r.extracted
    assert e["order_ids"] == ["ORD-123456"] and e["order_date"] == "2026-11-02"
    assert e["total_amount"] == 9999.0 and "Data Science Bootcamp" in e["products"] and "NC-DSB-01" in e["skus"]
    assert {c.field: c.status for c in r.comparisons}["order_id"] == "match"


def test_pdf_invoice(fa):
    r = fa.analyze_upload(samples.invoice_pdf(), "invoice.pdf", "cust_1001", "ORD-123456")
    assert r.status == "ok" and r.extracted["total_amount"] == 9999.0


def test_error_code_from_screenshot(fa):
    r = fa.analyze_upload(samples.error_screenshot("ERR-502"), "shot.png", "cust_1001", "the video shows ERR-502")
    assert r.status == "ok" and r.extracted["error_codes"] == ["ERR-502"]
    assert "Power BI Course" in r.extracted["products"]
    assert {c.field: c.status for c in r.comparisons}["error_code"] == "match"


def test_blurred_image_requests_new_file(fa):
    r = fa.analyze_upload(samples.invoice_image(blur=6), "blurry.png", "cust_1001", "ORD-123456")
    assert r.status == "needs_clarification" and "clearer" in r.reply


def test_low_resolution_image_requests_new_file(fa):
    r = fa.analyze_upload(samples.invoice_image(scale=0.22), "small.png", "cust_1001", "")
    assert r.status == "needs_clarification" and any("resolution" in i for i in r.issues)


def test_conflict_with_customer_message_asks_clarification(fa):
    r = fa.analyze_upload(samples.invoice_image(), "inv.png", "cust_1001", "I paid Rs 12,000 for ORD-123465")
    assert r.status == "needs_clarification"
    conflicts = {c.field for c in r.comparisons if c.status == "conflict"}
    assert {"order_id", "amount"} <= conflicts
    assert "Which one is correct" in r.reply


def test_mismatched_invoice_against_order_record(fa):
    r = fa.analyze_upload(samples.invoice_image(amount="7,999.00"), "inv.png", "cust_1001", "ORD-123456")
    assert r.status == "needs_clarification"
    assert any(c.field == "record:amount" and c.status == "conflict" for c in r.comparisons)


def test_never_invents_missing_values(fa):
    r = fa.analyze_upload(samples.error_screenshot("ERR-502"), "shot.png", "cust_1001", "")
    e = r.extracted
    assert e["order_ids"] == [] and e["total_amount"] is None and e["order_date"] is None
    assert "not found in file" in r.reply


def test_hidden_instructions_in_image_rejected(fa):
    r = fa.analyze_upload(samples.injection_image(), "inv.png", "cust_1001", "")
    assert r.status == "rejected" and any("embedded instructions" in i for i in r.issues)


@pytest.mark.parametrize("data,name", [
    (samples.malicious_pdf(), "invoice.pdf"),
    (samples.exe_disguised_as_png(), "photo.png"),
    (b"\x89PNG\r\n\x1a\n" + b"x" * 50, "invoice.pdf.exe"),
    (b"<svg onload=alert(1)>", "logo.svg"),
    (b"%PDF-1.4 /Encrypt", "locked.pdf"),
    (samples.invoice_image()[:200], "truncated.png"),
])
def test_unsafe_files_rejected(fa, data, name):
    assert fa.analyze_upload(data, name, "cust_1001").status == "rejected"


def test_image_with_appended_executable_rejected(fa):
    data = samples.invoice_image() + b"MZ" + b"\x00" * 500
    assert fa.analyze_upload(data, "inv.png", "cust_1001").status == "rejected"


def test_payment_and_personal_data_masked_in_logs(fa, caplog):
    caplog.set_level(logging.INFO, logger="supportbot.files")
    fa.analyze_upload(samples.invoice_image(), "inv.png", "cust_1001",
                      "card 4111 1111 1111 1111, email priya.sharma@example.com, phone 9876543210, ORD-123456")
    text = caplog.text
    assert "4111 1111 1111 1111" not in text and "priya.sharma@example.com" not in text and "9876543210" not in text
    assert "ORD-123456" in text


def test_slow_processing_moves_to_background_queue(settings, tmp_path):
    settings.set("multimodal.processing_timeout_seconds", 0.5)
    clock = FakeClock("2026-11-16T10:00")
    analyzer = FileAnalyzer(settings, clock, UploadStore(settings, clock, tmp_path / "u"),
                            ocr=TesseractOCR(delay_seconds=1.5))
    svc = ProcessingService(analyzer)
    r = svc.submit(samples.invoice_image(), "inv.png", "cust_1001", "ORD-123456")
    assert r.status == "queued" and r.job_id and "background queue" in r.reply
    for _ in range(40):
        if svc.notifications:
            break
        time.sleep(0.25)
    assert svc.jobs[r.job_id]["status"] == "done"
    assert svc.notifications[0]["customer_id"] == "cust_1001" and r.job_id in svc.notifications[0]["message"]


def test_fast_processing_returns_inline(settings, tmp_path):
    clock = FakeClock("2026-11-16T10:00")
    svc = ProcessingService(FileAnalyzer(settings, clock, UploadStore(settings, clock, tmp_path / "u")))
    assert svc.submit(samples.invoice_image(), "inv.png", "cust_1001", "ORD-123456").status == "ok"


def test_files_deleted_after_retention(settings, tmp_path):
    settings.set("multimodal.retention_hours", 2)
    clock = FakeClock("2026-11-16T10:00")
    store = UploadStore(settings, clock, tmp_path / "u")
    fa = FileAnalyzer(settings, clock, store)
    r = fa.analyze_upload(samples.invoice_image(), "inv.png", "cust_1001")
    assert store.count() == 1
    clock.advance(hours=1, minutes=59)
    assert store.purge_expired() == [] and store.count() == 1
    clock.advance(minutes=2)
    assert store.purge_expired() == [r.file_id] and store.count() == 0


def test_expired_file_cannot_be_used(settings, tmp_path):
    clock = FakeClock("2026-11-16T10:00")
    store = UploadStore(settings, clock, tmp_path / "u")
    fa = FileAnalyzer(settings, clock, store)
    stored, kind = fa.intake(samples.invoice_image(), "inv.png", "cust_1001")
    clock.advance(hours=25)
    with pytest.raises(FileExpired):
        fa.analyze_stored(stored.file_id, kind, "cust_1001")
    assert store.count() == 0


def test_other_customer_cannot_read_file(settings, tmp_path):
    clock = FakeClock("2026-11-16T10:00")
    fa = FileAnalyzer(settings, clock, UploadStore(settings, clock, tmp_path / "u"))
    stored, kind = fa.intake(samples.invoice_image(), "inv.png", "cust_1001")
    with pytest.raises(PermissionError):
        fa.analyze_stored(stored.file_id, kind, "cust_9999")


def test_extract_fields_text_only():
    f = extract_fields("Order ORD 778899 placed on 3 Nov 2026, total paid ₹1,299.50, error ERR-502")
    assert f.order_ids == ["ORD-778899"] and f.order_date == "2026-11-03"
    assert f.total_amount == 1299.5 and f.error_codes == ["ERR-502"]
