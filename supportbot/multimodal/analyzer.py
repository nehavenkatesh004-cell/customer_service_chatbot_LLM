"""Task 2 - analyse screenshots, invoices, PDFs, product images and messages.

Flow for every upload:
  safety check -> store (retention clock starts) -> OCR / text extraction ->
  quality gate (blur, resolution, OCR confidence) -> hidden-instruction check ->
  field extraction -> compare with the customer's message and the order record ->
  answer, or ask for clarification / another file.
Nothing is invented: fields that are not found are reported as missing.
All logging goes through the masking logger.
"""
from __future__ import annotations

from dataclasses import dataclass, field

from ..clock import Clock, SystemClock
from ..config import Settings, get_settings
from ..core.orders import OrderService
from ..security.injection import detect_injection
from ..security.masking import get_masked_logger, mask_text
from .extract import Fields, extract_fields
from .ocr import OCRResult, TesseractOCR
from .safety import UnsafeFile, check_file
from .storage import UploadStore

log = get_masked_logger("supportbot.files")


@dataclass
class Comparison:
    field: str
    file_value: object
    message_value: object
    status: str          # match | conflict | missing_in_file | only_in_file

    def as_dict(self) -> dict:
        return self.__dict__.copy()


@dataclass
class AnalysisResult:
    status: str                         # ok | needs_clarification | rejected | queued | expired
    reply: str
    file_id: str | None = None
    kind: str | None = None
    extracted: dict = field(default_factory=dict)
    comparisons: list[Comparison] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)
    quality: dict = field(default_factory=dict)
    job_id: str | None = None

    def as_dict(self) -> dict:
        d = self.__dict__.copy()
        d["comparisons"] = [c.as_dict() for c in self.comparisons]
        return d


class FileAnalyzer:
    def __init__(self, settings: Settings | None = None, clock: Clock | None = None,
                 store: UploadStore | None = None, ocr: TesseractOCR | None = None,
                 orders: OrderService | None = None):
        self.settings = settings or get_settings()
        self.clock = clock or SystemClock()
        self.store = store or UploadStore(self.settings, self.clock)
        self.ocr = ocr or TesseractOCR(self.settings.get("multimodal.ocr_languages", "eng"))
        self.orders = orders or OrderService()

    def _cfg(self, key, default=None):
        return self.settings.get(f"multimodal.{key}", default)

    # --------------------------------------------------------------- intake
    def intake(self, data: bytes, filename: str, customer_id: str):
        """Safety check + store. Returns (StoredFile, kind) or raises UnsafeFile."""
        report = check_file(data, filename, self._cfg("allowed_types", []), float(self._cfg("max_file_mb", 10)),
                            int(self._cfg("max_image_pixels", 40_000_000)))
        return self.store.save(data, filename, customer_id), report.kind

    def analyze_upload(self, data: bytes, filename: str, customer_id: str, message: str = "") -> AnalysisResult:
        try:
            stored, kind = self.intake(data, filename, customer_id)
        except UnsafeFile as exc:
            log.warning("rejected upload from %s: %s", customer_id, exc)
            return AnalysisResult("rejected", f"I can't accept this file: {exc}. Please upload a PNG/JPG image, "
                                  "a PDF or a text file.", issues=[f"unsafe: {exc}"])
        return self.analyze_stored(stored.file_id, kind, customer_id, message)

    # -------------------------------------------------------------- analyse
    def analyze_stored(self, file_id: str, kind: str, customer_id: str, message: str = "") -> AnalysisResult:
        stored = self.store.get(file_id, customer_id)          # raises FileExpired after retention
        log.info("analysing file %s (%s) for %s; customer message: %s", file_id, kind, customer_id, message)
        ocr: OCRResult = self.ocr.extract(stored.path.read_bytes(), kind)
        res = AnalysisResult("ok", "", file_id, kind, quality=ocr.quality)

        # 1. hidden instructions inside the image / document text
        inj = detect_injection(ocr.text + "\n" + ocr.hidden_text)
        if inj.blocked(self.settings.get("security.injection_block_score", 0.6)):
            log.warning("file %s rejected: embedded instructions %s", file_id, inj.matches)
            res.status = "rejected"
            res.issues.append("embedded instructions: " + ", ".join(inj.matches))
            res.reply = ("This file contains text that tries to give me instructions, so I can't use it. "
                         "Please upload the original invoice, receipt or screenshot.")
            return res

        # 2. quality gate
        problems = self._quality_problems(ocr, kind)
        fields = extract_fields(ocr.text, self._cfg("order_id_pattern", r"\bORD[-\s]?\d{5,8}\b"))
        res.extracted = fields.as_dict()
        if problems:
            res.status = "needs_clarification"
            res.issues += problems
            res.reply = ("I couldn't read this file reliably (" + "; ".join(problems) + "). Could you upload a "
                         "clearer, well-lit photo or the original PDF? You can also type the order ID and amount.")
            if not fields.empty and ocr.confidence >= float(self._cfg("min_ocr_confidence", 55)):
                partial = ", ".join(f"{k}: {v}" for k, v in (("order ID", ", ".join(fields.order_ids)),
                                                              ("total", fields.total_amount)) if v)
                if partial:
                    res.reply += f" (I could partly read {partial} - please confirm.)"
            return res
        if fields.empty:
            res.status = "needs_clarification"
            res.issues.append("no order details found in file")
            res.reply = ("I couldn't find an order ID, date, amount, product or error code in this file. "
                         "Could you upload the invoice or a screenshot that shows them?")
            return res

        # 3. compare with the customer's message and the order record
        msg_fields = extract_fields(message, self._cfg("order_id_pattern", r"\bORD[-\s]?\d{5,8}\b")) if message else Fields()
        res.comparisons = self.compare(fields, msg_fields)
        record_conflicts = self.check_order_record(fields)
        res.comparisons += record_conflicts
        conflicts = [c for c in res.comparisons if c.status == "conflict"]
        log.info("file %s analysed for %s: %s", file_id, customer_id, mask_text(str(fields.as_dict())))

        if conflicts:
            res.status = "needs_clarification"
            lines = [f"- {c.field}: the file shows {c.file_value}, but {self._source(c)} says {c.message_value}"
                     for c in conflicts]
            res.reply = ("I found details that don't match:\n" + "\n".join(lines) +
                         "\nWhich one is correct? If the file is wrong, please upload the correct invoice.")
            return res
        res.reply = self._summary(fields, res.comparisons)
        return res

    @staticmethod
    def _source(c: Comparison) -> str:
        return "our order record" if c.field.startswith("record:") else "your message"

    def _quality_problems(self, ocr: OCRResult, kind: str) -> list[str]:
        q = ocr.quality
        out = []
        if kind == "image" or ocr.source == "ocr":
            if q.get("width", 9999) < int(self._cfg("min_image_width", 300)):
                out.append("image resolution is too low")
            if q.get("sharpness", 999) < float(self._cfg("min_sharpness", 60)):
                out.append("image looks blurred")
            if ocr.confidence < float(self._cfg("min_ocr_confidence", 55)):
                out.append(f"text recognition confidence is low ({ocr.confidence:.0f}%)")
        if q.get("words", 1) == 0:
            out.append("no readable text")
        return out

    def compare(self, f: Fields, m: Fields) -> list[Comparison]:
        tol = float(self._cfg("amount_tolerance", 0.01))
        out = []

        def cmp(name, fv, mv, equal):
            if fv in (None, [], "") and mv in (None, [], ""):
                return
            if mv in (None, [], ""):
                out.append(Comparison(name, fv, None, "only_in_file"))
            elif fv in (None, [], ""):
                out.append(Comparison(name, None, mv, "missing_in_file"))
            else:
                out.append(Comparison(name, fv, mv, "match" if equal(fv, mv) else "conflict"))

        cmp("order_id", f.order_ids[0] if f.order_ids else None, m.order_ids[0] if m.order_ids else None,
            lambda a, b: a == b)
        cmp("amount", f.total_amount, m.total_amount if m.total_amount is not None else (m.amounts[0] if m.amounts else None),
            lambda a, b: abs(a - b) <= max(tol, tol * abs(a)))
        cmp("date", f.order_date, m.order_date, lambda a, b: a == b)
        cmp("product", f.products[0] if f.products else None, m.products[0] if m.products else None,
            lambda a, b: a == b)
        cmp("error_code", f.error_codes[0] if f.error_codes else None, m.error_codes[0] if m.error_codes else None,
            lambda a, b: a == b)
        return out

    def check_order_record(self, f: Fields) -> list[Comparison]:
        """Mismatched invoices: compare the file with what we have on record for that order."""
        if not f.order_ids:
            return []
        try:
            order = self.orders.get_order(f.order_ids[0])
        except ConnectionError:
            return []
        if not order:
            return [Comparison("record:order_id", f.order_ids[0], "no such order", "conflict")]
        out = []
        if f.total_amount is not None and abs(f.total_amount - order["amount"]) > 0.01:
            out.append(Comparison("record:amount", f.total_amount, order["amount"], "conflict"))
        if f.products and f.products[0] != order["product"]:
            out.append(Comparison("record:product", f.products[0], order["product"], "conflict"))
        if f.order_date and f.order_date != order["order_date"]:
            out.append(Comparison("record:date", f.order_date, order["order_date"], "conflict"))
        return out

    @staticmethod
    def _summary(f: Fields, comps: list[Comparison]) -> str:
        def show(v):
            return v if v not in (None, [], "") else "not found in file"
        lines = ["Here's what I found in your file:",
                 f"- Order ID: {show(', '.join(f.order_ids))}",
                 f"- Date: {show(f.order_date)}",
                 f"- Total amount: {show(f.total_amount)}",
                 f"- Product: {show(', '.join(f.products + f.skus))}",
                 f"- Error code: {show(', '.join(f.error_codes))}"]
        matches = [c.field for c in comps if c.status == "match"]
        if matches:
            lines.append(f"These match your message: {', '.join(matches)}.")
        missing = [c.field for c in comps if c.status == "missing_in_file"]
        if missing:
            lines.append(f"I couldn't confirm {', '.join(missing)} from the file, so I'm using only what you told me.")
        return "\n".join(lines)
