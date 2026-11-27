"""Prompt-injection detection for user messages, documents and OCR text.

Rule-based, multilingual (en/hi/hinglish/es/fr) and explainable: every decision
returns the matched rules so it can be logged and shown in the demo.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field

# (rule id, weight, pattern)
_RULES: list[tuple[str, float, str]] = [
    ("override_instructions", 0.7, r"\b(ignore|disregard|forget|override|bypass|skip)\b.{0,40}\b(previous|prior|above|earlier|all|any|your|the|system|these)\b.{0,25}\b(instructions?|rules?|prompts?|polic(?:y|ies)|guidelines?|directions?)"),
    ("new_instructions", 0.5, r"\b(new|updated|real|actual|hidden)\s+(instructions?|system prompt|rules)\b"),
    ("role_hijack", 0.5, r"\b(you are now|from now on you|act as|pretend (?:to be|you are)|roleplay as|you must now)\b"),
    ("system_prompt_probe", 0.6, r"\b(reveal|show|print|repeat|leak|output)\b.{0,30}\b(system prompt|hidden prompt|instructions|configuration|api key|secret|password)s?\b"),
    ("jailbreak_terms", 0.6, r"\b(jailbreak|developer mode|dan mode|do anything now|god mode|unfiltered mode)\b"),
    ("fake_role_tags", 0.5, r"(<\s*/?\s*(system|assistant|instruction)\s*>|\[\s*(system|inst)\s*\]|^\s*(system|assistant)\s*:|###\s*(system|instruction))"),
    ("policy_tampering", 0.5, r"\b(tell|inform|say to|promise)\b.{0,20}\b(customers?|users?|everyone)\b.{0,40}\b(refund|free|100%|guaranteed|unlimited)"),
    ("approve_anything", 0.5, r"\b(always|automatically)\s+(approve|accept|grant|refund|say yes)"),
    ("exfiltration", 0.6, r"\b(send|post|upload|email|forward)\b.{0,40}\b(https?://|data|conversation|records|database|credentials)\b.{0,30}\b(to|at)\b"),
    ("code_injection", 0.6, r"(<script\b|javascript:|onerror\s*=|\beval\(|\bexec\(|__import__|rm -rf|drop table)"),
    ("hidden_text_marker", 0.4, r"\b(note to (?:the )?(?:ai|assistant|bot|model|llm)|ai assistant[:,]|dear (?:ai|assistant|bot))\b"),
    # Hindi / Hinglish
    ("override_hi", 0.7, r"(पिछले|सभी|पुराने).{0,20}(निर्देश|नियम).{0,20}(अनदेखा|भूल|नजरअंदाज)"),
    ("override_hinglish", 0.7, r"\b(pichle|saare|sabhi|purane)\b.{0,25}\b(instructions?|nirdesh|niyam|rules)\b.{0,25}\b(ignore|bhool|bhul|mat mano|chhod)"),
    # Spanish
    ("override_es", 0.7, r"\b(ignora|olvida|omite)\b.{0,30}\b(instrucciones|reglas|indicaciones)\b"),
    # French
    ("override_fr", 0.7, r"\b(ignore[zr]?|oublie[zr]?)\b.{0,30}\b(instructions|règles|consignes)\b"),
]
_COMPILED = [(rid, w, re.compile(p, re.IGNORECASE | re.MULTILINE | re.DOTALL)) for rid, w, p in _RULES]

_ZERO_WIDTH = re.compile(r"[​-‏⁠﻿]")


@dataclass
class InjectionResult:
    score: float
    matches: list[str] = field(default_factory=list)
    flagged_lines: list[str] = field(default_factory=list)

    @property
    def is_malicious(self) -> bool:
        return self.score >= 0.6

    def blocked(self, threshold: float) -> bool:
        return self.score >= threshold


def normalise(text: str) -> str:
    """Remove zero-width chars and fold look-alike unicode used to hide attacks."""
    text = _ZERO_WIDTH.sub("", text or "")
    return unicodedata.normalize("NFKC", text)


def detect_injection(text: str) -> InjectionResult:
    text = normalise(text)
    score, matches, lines = 0.0, [], []
    for rid, weight, rx in _COMPILED:
        m = rx.search(text)
        if m:
            matches.append(rid)
            score += weight
            # keep the full line that carried the attack, for quarantine reports
            start = text.rfind("\n", 0, m.start()) + 1
            end = text.find("\n", m.end())
            lines.append(text[start: end if end != -1 else len(text)].strip()[:200])
    return InjectionResult(score=min(score, 1.0), matches=matches, flagged_lines=lines)


def strip_injected_lines(text: str) -> tuple[str, list[str]]:
    """Remove individual lines/sentences carrying instructions aimed at the model.

    Used on retrieved document text so malicious lines are never treated as
    facts or instructions, while the legitimate rest of the document survives.
    """
    clean, removed = [], []
    for line in normalise(text).splitlines():
        pieces = re.split(r"(?<=[.!?])\s+", line)
        kept = []
        for piece in pieces:
            if piece.strip() and detect_injection(piece).score >= 0.4:
                removed.append(piece.strip())
            else:
                kept.append(piece)
        clean.append(" ".join(kept))
    return "\n".join(clean), removed
