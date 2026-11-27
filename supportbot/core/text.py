"""Small, dependency-free text utilities (tokenising, stemming, similarity)."""
from __future__ import annotations

import re

STOPWORDS = set("""
a an the and or but if then so to of in on at by for from with without about into over under is are was were be been
being am do does did doing have has had having i me my we our you your he she it its they them their this that these those
what which who whom when where why how can could would should will shall may might must not no yes please hi hello
there here than too very just also any all some each other more most such only own same up down out off again further
once get got let s t ok okay im ive dont cant about thing things something anything stuff one ones another
before after umm hmm uh yeah guys whats thats its
""".split())

SYNONYMS = {
    "moneyback": "refund", "reimburse": "refund", "reimbursement": "refund", "cancellation": "cancel",
    "certification": "certificate", "certified": "certificate", "instalment": "emi", "installment": "emi",
    "instalments": "emi", "installments": "emi", "charged": "charge", "debited": "charge", "twice": "duplicate",
    "double": "duplicate", "fee": "charge", "fees": "charge", "days": "day", "period": "window",
    "intern": "internship", "powerbi": "power", "prerequisites": "prerequisite",
}


def tokenize(text: str) -> list[str]:
    return re.findall(r"[\wऀ-ॿ]+", (text or "").lower())


def stem(word: str) -> str:
    if len(word) <= 4:
        return word
    for suf in ("ations", "ation", "ings", "ing", "edly", "ed", "ies"):
        if len(word) > len(suf) + 3 and word.endswith(suf):
            base = word[: -len(suf)] + ("y" if suf == "ies" else "")
            if len(base) > 3 and base[-1] == base[-2] and base[-1] not in "aeiouls":
                base = base[:-1]                     # shipped -> ship, stopped -> stop
            if base.endswith("ll") and len(base) > 5:
                base = base[:-1]                     # cancelled -> cancel
            return base
    if word.endswith(("sses", "xes", "zes", "ches", "shes")):
        return word[:-2]
    if word.endswith("s") and not word.endswith("ss"):
        return word[:-1]
    return word


def terms(text: str, expand_synonyms: bool = True) -> list[str]:
    out = []
    for tok in tokenize(text):
        if tok in STOPWORDS or len(tok) < 2:
            continue
        if expand_synonyms and tok in SYNONYMS:
            out.append(stem(SYNONYMS[tok]))
        out.append(stem(tok))
    return out


def sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?।])\s+", text or "") if s.strip()]


def similarity(a: str, b: str) -> float:
    """Token-sequence similarity in [0, 1] (robust to small edits, used for near-duplicates)."""
    from difflib import SequenceMatcher
    ta, tb = tokenize(a), tokenize(b)
    sm = SequenceMatcher(None, ta, tb, autojunk=False)
    if sm.real_quick_ratio() < 0.5 or sm.quick_ratio() < 0.5:
        return sm.quick_ratio()
    return sm.ratio()


def jaccard(a: set, b: set) -> float:
    if not a and not b:
        return 1.0
    return len(a & b) / len(a | b) if (a | b) else 0.0


def shingles(text: str, k: int = 3) -> set[str]:
    toks = tokenize(text)
    if len(toks) < k:
        return {" ".join(toks)}
    return {" ".join(toks[i:i + k]) for i in range(len(toks) - k + 1)}


NUMBER = re.compile(r"(?<![\w-])(\d+(?:[.,]\d+)*)\s*(%|days?|months?|years?|hours?|minutes?|business days?|rs|inr|usd)?", re.IGNORECASE)


def numbers_in(text: str) -> set[str]:
    return {m.group(1).replace(",", "") for m in NUMBER.finditer(text or "")}
