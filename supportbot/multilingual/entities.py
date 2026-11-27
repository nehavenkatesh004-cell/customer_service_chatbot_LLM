"""Entity extraction and protection.

Names, order IDs, dates and product codes must survive any text processing
(spell-correction, translation, templating) unchanged. protect() swaps them for
placeholders; restore() puts the exact original strings back.
"""
from __future__ import annotations

import re

from ..core.dates import find_dates

# Nullclass course catalogue: canonical name -> how learners usually refer to it
COURSES = {
    "Data Science Bootcamp": ["data science bootcamp", "data science", "bootcamp", "ds bootcamp"],
    "Power BI Course": ["power bi course", "power bi", "powerbi"],
    "Excel Course": ["excel course", "excel"],
    "SQL Course": ["sql course", "sql"],
    "Python Course": ["python course", "python"],
    "Gen AI Course": ["gen ai course", "gen-ai course", "gen ai", "gen-ai", "generative ai", "genai"],
}
PRODUCTS = list(COURSES)


def find_products(text: str) -> list[str]:
    """Canonical course names mentioned in the text (aliases allowed, longest match first)."""
    low = f" {(text or '').lower()} "
    found = []
    for name, aliases in COURSES.items():
        for alias in sorted(aliases, key=len, reverse=True):
            if re.search(rf"(?<![\w-]){re.escape(alias)}(?![\w-])", low):
                found.append(name)
                break
    return found
PATTERNS = {
    "order_id": re.compile(r"\bORD-?\d{5,8}\b", re.IGNORECASE),
    "product_code": re.compile(r"\b(?:NC|SKU)-[A-Z0-9]{2,}(?:-[A-Z0-9]+)*\b"),
    "email": re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.]+\b"),
    "phone": re.compile(r"(?<!\w)\+?\d[\d\s-]{8,}\d(?!\w)"),
    "error_code": re.compile(r"\b(?:E\d{3,4}|ERR[-_]?\d{2,5}|0x[0-9A-Fa-f]{2,8})\b"),
}
NAME_PATTERNS = [
    re.compile(r"\b(?i:my name is|this is|i am|i'm)\s+([A-Z][a-z]+(?:\s+[A-Z][a-z]+)?)"),
    re.compile(r"\bmera naam\s+([A-Z]?[a-z]+(?:\s+[A-Z]?[a-z]+)?)\s+(?:hai|h)\b", re.IGNORECASE),
    re.compile(r"मेरा नाम\s+(\S+(?:\s+\S+)?)\s+है"),
    re.compile(r"\b(?i:me llamo|mi nombre es|soy)\s+([A-ZÁÉÍÓÚ][a-záéíóúñ]+(?:\s+[A-Z][a-záéíóúñ]+)?)"),
    re.compile(r"\b(?i:je m'appelle|je suis|mon nom est)\s+([A-ZÉ][a-zéèêàç]+(?:\s+[A-Z][a-zéèêàç]+)?)"),
]
_NOT_NAMES = {"Sorry", "Not", "Very", "Still", "Waiting", "Angry", "Here", "Happy", "Calling", "Writing"}


def extract_entities(text: str) -> dict[str, list[str]]:
    text = text or ""
    found: dict[str, list[str]] = {}
    for kind, rx in PATTERNS.items():
        vals = [m.group(0) for m in rx.finditer(text)]
        if kind == "product_code":
            vals = [v for v in vals if not PATTERNS["order_id"].fullmatch(v) and not PATTERNS["error_code"].fullmatch(v)]
        if kind == "phone":
            vals = [v for v in vals if len(re.sub(r"\D", "", v)) >= 10]
        if vals:
            found[kind] = list(dict.fromkeys(vals))
    dates = [d.text for d in find_dates(text)]
    if dates:
        found["date"] = dates
    prods = find_products(text)
    if prods:
        found["product"] = prods
    names = []
    for rx in NAME_PATTERNS:
        for m in rx.finditer(text):
            name = m.group(1).strip()
            if name.split()[0] not in _NOT_NAMES and not name.lower().startswith(("ord", "nc-")) \
                    and not find_products(name):
                names.append(name)
    if names:
        found["name"] = list(dict.fromkeys(names))
    return found


def protect(text: str) -> tuple[str, dict[str, str]]:
    """Replace entities with ⟦n⟧ placeholders so later processing can't alter them."""
    mapping: dict[str, str] = {}
    spans = []
    for kind, vals in extract_entities(text).items():
        for v in vals:
            for m in re.finditer(re.escape(v), text):
                spans.append((m.start(), m.end(), v))
    spans.sort(key=lambda s: (s[0], -(s[1] - s[0])))
    out, pos = [], 0
    for start, end, val in spans:
        if start < pos:
            continue
        key = f"⟦{len(mapping)}⟧"
        mapping[key] = val
        out.append(text[pos:start])
        out.append(key)
        pos = end
    out.append(text[pos:])
    return "".join(out), mapping


def restore(text: str, mapping: dict[str, str]) -> str:
    for key, val in mapping.items():
        text = text.replace(key, val)
    return text
