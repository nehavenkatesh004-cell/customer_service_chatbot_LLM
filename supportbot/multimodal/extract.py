"""Field extraction from OCR text or customer messages.

Extracts order IDs, dates, amounts (with the invoice total), product names and
SKUs, error codes and invoice numbers. A field that is not present stays None
or empty - values are never guessed or filled in.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from ..core.dates import find_dates
from ..multilingual.entities import find_products

CURRENCY = r"(?:₹|rs\.?|inr|\$|usd|€|eur)"
AMOUNT = re.compile(rf"(?i)(?:{CURRENCY})\s*([0-9][0-9,]*(?:\.\d{{1,2}})?)|([0-9][0-9,]*(?:\.\d{{1,2}})?)\s*(?:{CURRENCY})")
TOTAL_LINE = re.compile(r"(?i)\b(grand total|total amount|amount paid|amount due|total paid|net payable|total)\b")
ERROR_CODE = re.compile(r"\b(?:E\d{3,4}|ERR[-_ ]?\d{2,5}|0x[0-9A-F]{4,8})\b", re.IGNORECASE)
SKU = re.compile(r"\b(?:NC|SKU)-[A-Z0-9]{2,}(?:-[A-Z0-9]{1,})*\b")
INVOICE_NO = re.compile(r"(?i)\binvoice\s*(?:no\.?|number|#)\s*[:#]?\s*([A-Z0-9-]{4,})")
DATE_LABEL = re.compile(r"(?i)(order date|invoice date|date of purchase|purchase date|date)")


def _num(value: str) -> float | None:
    try:
        return float(value.replace(",", ""))
    except ValueError:
        return None


@dataclass
class Fields:
    order_ids: list[str] = field(default_factory=list)
    dates: list[str] = field(default_factory=list)
    order_date: str | None = None
    amounts: list[float] = field(default_factory=list)
    total_amount: float | None = None
    products: list[str] = field(default_factory=list)
    skus: list[str] = field(default_factory=list)
    error_codes: list[str] = field(default_factory=list)
    invoice_number: str | None = None

    def as_dict(self) -> dict:
        return self.__dict__.copy()

    @property
    def empty(self) -> bool:
        return not any([self.order_ids, self.dates, self.amounts, self.products, self.skus, self.error_codes])


def normalise_order_id(raw: str) -> str:
    digits = re.sub(r"\D", "", raw)
    return f"ORD-{digits}"


def extract_fields(text: str, order_pattern: str = r"\bORD[-\s]?\d{5,8}\b") -> Fields:
    text = text or ""
    f = Fields()
    f.order_ids = list(dict.fromkeys(normalise_order_id(m.group(0))
                                     for m in re.finditer(order_pattern, text, re.IGNORECASE)))
    found = find_dates(text)
    f.dates = [d.value.isoformat() for d in found]
    for d in found:   # prefer a date on a line labelled "order/invoice date"
        line_start = text.rfind("\n", 0, d.start) + 1
        if DATE_LABEL.search(text[line_start:d.start]):
            f.order_date = d.value.isoformat()
            break
    if f.order_date is None and f.dates:
        f.order_date = f.dates[0]
    for line in text.splitlines() or [text]:
        vals = [_num(m.group(1) or m.group(2)) for m in AMOUNT.finditer(line)]
        vals = [v for v in vals if v is not None]
        f.amounts.extend(vals)
        if vals and TOTAL_LINE.search(line):
            f.total_amount = vals[-1]          # the last total line wins (grand total after subtotal)
    if f.total_amount is None and len(f.amounts) == 1:
        f.total_amount = f.amounts[0]
    f.products = find_products(text)
    f.skus = list(dict.fromkeys(SKU.findall(text)))
    f.error_codes = list(dict.fromkeys(e.upper().replace(" ", "-") for e in ERROR_CODE.findall(text)))
    m = INVOICE_NO.search(text)
    f.invoice_number = m.group(1) if m else None
    return f
