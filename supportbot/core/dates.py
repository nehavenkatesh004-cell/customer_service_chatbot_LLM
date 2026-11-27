"""Date extraction shared by RAG (historical questions), OCR and tickets.

Supports ISO, numeric (day-first, Indian convention), and written month names
in English, Spanish, French and Hindi.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date

MONTHS = {
    # english
    "jan": 1, "january": 1, "feb": 2, "february": 2, "mar": 3, "march": 3, "apr": 4, "april": 4,
    "may": 5, "jun": 6, "june": 6, "jul": 7, "july": 7, "aug": 8, "august": 8, "sep": 9, "sept": 9,
    "september": 9, "oct": 10, "october": 10, "nov": 11, "november": 11, "dec": 12, "december": 12,
    # spanish
    "enero": 1, "febrero": 2, "marzo": 3, "abril": 4, "mayo": 5, "junio": 6, "julio": 7, "agosto": 8,
    "septiembre": 9, "setiembre": 9, "octubre": 10, "noviembre": 11, "diciembre": 12,
    # french
    "janvier": 1, "février": 2, "fevrier": 2, "mars": 3, "avril": 4, "mai": 5, "juin": 6, "juillet": 7,
    "août": 8, "aout": 8, "septembre": 9, "octobre": 10, "novembre": 11, "décembre": 12, "decembre": 12,
    # hindi
    "जनवरी": 1, "फरवरी": 2, "मार्च": 3, "अप्रैल": 4, "मई": 5, "जून": 6, "जुलाई": 7, "अगस्त": 8,
    "सितंबर": 9, "अक्टूबर": 10, "नवंबर": 11, "दिसंबर": 12,
}
_MONTH_ALT = "|".join(sorted((re.escape(m) for m in MONTHS), key=len, reverse=True))

ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
NUMERIC = re.compile(r"(?<![\w/.-])(\d{1,2})[/.-](\d{1,2})[/.-](\d{2,4})(?![\w/-]|\.\d)")
DAY_MONTH_YEAR = re.compile(rf"(?<!\w)(\d{{1,2}})(?:st|nd|rd|th)?\s*(?:de\s+)?({_MONTH_ALT})\.?,?\s*(?:de\s+)?(\d{{4}})(?!\w)", re.IGNORECASE)
MONTH_DAY_YEAR = re.compile(rf"(?<!\w)({_MONTH_ALT})\.?\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})(?!\w)", re.IGNORECASE)


@dataclass
class FoundDate:
    value: date
    text: str
    start: int
    end: int


def _mk(y: int, m: int, d: int) -> date | None:
    if y < 100:
        y += 2000
    try:
        return date(y, m, d)
    except ValueError:
        return None


def find_dates(text: str, day_first: bool = True) -> list[FoundDate]:
    found: list[FoundDate] = []
    taken: list[tuple[int, int]] = []

    def add(dt, m):
        if dt and not any(s <= m.start() < e for s, e in taken):
            found.append(FoundDate(dt, m.group(0), m.start(), m.end()))
            taken.append((m.start(), m.end()))

    for m in ISO.finditer(text):
        add(_mk(int(m.group(1)), int(m.group(2)), int(m.group(3))), m)
    for m in DAY_MONTH_YEAR.finditer(text):
        add(_mk(int(m.group(3)), MONTHS[m.group(2).lower()], int(m.group(1))), m)
    for m in MONTH_DAY_YEAR.finditer(text):
        add(_mk(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2))), m)
    for m in NUMERIC.finditer(text):
        a, b, y = int(m.group(1)), int(m.group(2)), int(m.group(3))
        d, mo = (a, b) if day_first else (b, a)
        if mo > 12 and d <= 12:  # obviously month-first
            d, mo = mo, d
        add(_mk(y, mo, d), m)
    found.sort(key=lambda f: f.start)
    return found


def first_date(text: str) -> date | None:
    dates = find_dates(text)
    return dates[0].value if dates else None


def parse_iso(value) -> date | None:
    if value in (None, "", "null"):
        return None
    if isinstance(value, date):
        return value
    return date.fromisoformat(str(value).strip())
