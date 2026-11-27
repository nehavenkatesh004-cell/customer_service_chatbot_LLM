"""Sensitive-data masking for logs, handoff summaries and monitoring.

Masks: payment cards (Luhn-checked), CVV/OTP/PIN values, bank account numbers,
UPI IDs, emails, phone numbers, Aadhaar and PAN numbers, IFSC codes.
Business identifiers needed for support (order IDs, product codes, amounts,
dates) are deliberately left intact.
"""
from __future__ import annotations

import logging
import re

EMAIL = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
UPI = re.compile(r"\b[A-Za-z0-9._-]{2,}@(?:ok)?[A-Za-z]{2,}\b(?!\.)")
CARD_CANDIDATE = re.compile(r"(?<![\w-])(?:\d[ -]?){12,18}\d(?![\w-])")
CVV = re.compile(r"(?i)\b(cvv|cvc|otp|pin|security code)\b(\s*(?:is|:|=|-)?\s*)(\d{3,8})\b")
CARD_EXPIRY = re.compile(r"(?i)\b(exp(?:iry)?(?: date)?)(\s*(?::|is)?\s*)(\d{2}\s*/\s*\d{2,4})\b")
AADHAAR = re.compile(r"(?<![\w-])\d{4}[ -]\d{4}[ -]\d{4}(?![\w-])")
PAN = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
PHONE = re.compile(r"(?<![\w-])(?:\+\d{1,3}[\s-]?)?(?:\(?\d{2,5}\)?[\s-]?)?\d{3,5}[\s-]?\d{4,5}(?![\w-])")
ACCOUNT_KEYWORD = re.compile(r"(?i)\b(a/c|account(?: no\.?| number)?|acct)(\s*(?:no\.?|number|#|:)?\s*)(\d{6,18})\b")


def luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def _mask_card(match: re.Match) -> str:
    raw = match.group(0)
    digits = re.sub(r"\D", "", raw)
    if 13 <= len(digits) <= 19 and luhn_ok(digits):
        return f"[CARD ****{digits[-4:]}]"
    if len(digits) >= 12:
        return f"[NUMBER ****{digits[-4:]}]"
    return raw


def _mask_email(match: re.Match) -> str:
    user, domain = match.group(0).split("@", 1)
    return f"{user[0]}***@{domain}"


def _mask_phone(match: re.Match) -> str:
    raw = match.group(0)
    digits = re.sub(r"\D", "", raw)
    if len(digits) < 10 or len(digits) > 13:
        return raw
    return f"[PHONE ******{digits[-4:]}]"


def mask_text(text: str | None) -> str:
    if not text:
        return text or ""
    out = CVV.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", text)
    out = CARD_EXPIRY.sub(lambda m: f"{m.group(1)}{m.group(2)}[REDACTED]", out)
    out = ACCOUNT_KEYWORD.sub(lambda m: f"{m.group(1)}{m.group(2)}[ACCOUNT ****{m.group(3)[-4:]}]", out)
    out = EMAIL.sub(_mask_email, out)
    out = UPI.sub(lambda m: f"[UPI {m.group(0)[0]}***]", out)
    out = CARD_CANDIDATE.sub(_mask_card, out)
    out = AADHAAR.sub(lambda m: f"[ID ****{m.group(0)[-4:]}]", out)
    out = PAN.sub("[PAN REDACTED]", out)
    out = IFSC.sub("[IFSC REDACTED]", out)
    out = PHONE.sub(_mask_phone, out)
    return out


def mask_name(name: str | None) -> str:
    if not name:
        return ""
    parts = []
    for p in name.split():
        parts.append(p[0] + "*" * max(1, len(p) - 2) + (p[-1] if len(p) > 2 else ""))
    return " ".join(parts)


def mask_obj(obj):
    """Recursively mask strings inside dicts/lists (for structured logs)."""
    if isinstance(obj, str):
        return mask_text(obj)
    if isinstance(obj, dict):
        return {k: mask_obj(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return type(obj)(mask_obj(v) for v in obj)
    return obj


class MaskingFilter(logging.Filter):
    """Attach to any handler: every log line is masked before it is written."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            msg = record.getMessage()
        except Exception:  # pragma: no cover
            msg = str(record.msg)
        record.msg = mask_text(msg)
        record.args = ()
        return True


def get_masked_logger(name: str = "supportbot") -> logging.Logger:
    logger = logging.getLogger(name)
    if not any(isinstance(f, MaskingFilter) for f in logger.filters):
        logger.addFilter(MaskingFilter())
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.addFilter(MaskingFilter())
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(name)s: %(message)s"))
        logger.addHandler(handler)
        logger.setLevel(logging.INFO)
    return logger
