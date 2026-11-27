"""Task 5 - multilingual sentiment analysis.

Labels: positive, neutral, negative, frustrated, urgent, sarcastic.
Explainable rule/lexicon model: every result lists the signals that produced
it, plus per-label probabilities and a confidence score. The current message
is combined with a decayed view of the conversation history.
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

from . import lexicon as L

LABELS = ["positive", "neutral", "negative", "frustrated", "urgent", "sarcastic"]
NEGATIVE_LABELS = {"negative", "frustrated", "sarcastic"}
_B = r"[\wऀ-ॿ']"


def _find(text: str, phrases: list[str]) -> list[tuple[str, int]]:
    hits = []
    for p in phrases:
        if not p:
            continue
        if re.fullmatch(r"[^\w\s]+", p):          # emoji / punctuation marker
            if p in text:
                hits.append((p, text.index(p)))
            continue
        for m in re.finditer(rf"(?<!{_B}){re.escape(p)}(?!{_B})", text):
            hits.append((p, m.start()))
    return hits


def _all(lex: dict) -> list[str]:
    return [p for words in lex.values() for p in words]


POS, NEG, FRUS, URG = _all(L.POSITIVE), _all(L.NEGATIVE), _all(L.FRUSTRATION), _all(L.URGENT)


@dataclass
class SentimentResult:
    label: str
    confidence: float
    probabilities: dict
    polarity: float
    signals: list[str] = field(default_factory=list)
    conversation_label: str = "neutral"
    history_negativity: float = 0.0

    @property
    def is_negative(self) -> bool:
        return self.label in NEGATIVE_LABELS or (self.label == "urgent" and self.polarity < 0)

    def as_dict(self) -> dict:
        return {"label": self.label, "confidence": self.confidence, "polarity": self.polarity,
                "conversation_label": self.conversation_label, "signals": self.signals,
                "probabilities": self.probabilities}


class SentimentAnalyzer:
    def __init__(self, history_decay: float = 0.6, min_confidence: float = 0.45):
        self.decay = history_decay
        self.min_confidence = min_confidence

    def analyze(self, message: str, history: list["SentimentResult"] | None = None) -> SentimentResult:
        raw = message or ""
        text = raw.lower()
        signals: list[str] = []

        # positive words, flipped when negated ("not good", "pas bon", "accha nahi")
        pos = neg = 0.0
        pos_hits = []
        for p, idx in _find(text, POS):
            before = re.findall(r"[\wऀ-ॿ']+", text[:idx])[-3:]
            after = re.findall(r"[\wऀ-ॿ']+", text[idx + len(p):])[:1]
            if set(before) & L.NEGATORS or set(after) & {"nahi", "nahin", "नहीं"}:
                neg += 1
                signals.append(f"negated:{p}")
            else:
                pos += 1
                pos_hits.append((p, idx))
        neg_hits = _find(text, NEG)
        neg += len(neg_hits)
        signals += [f"neg:{p}" for p, _ in neg_hits] + [f"pos:{p}" for p, _ in pos_hits]

        frus_hits = _find(text, FRUS)
        frus = float(len(frus_hits))
        signals += [f"frustration:{p}" for p, _ in frus_hits]
        letters = [c for c in raw if c.isalpha() and c.isascii()]
        if len(letters) >= 8 and sum(c.isupper() for c in letters) / len(letters) > 0.6:
            frus += 1
            signals.append("ALL_CAPS")
        if re.search(r"[!?]{2,}", raw):
            frus += 0.5
            signals.append("repeated_punctuation")

        urg_hits = _find(text, URG)
        urg = float(len(urg_hits))
        signals += [f"urgent:{p}" for p, _ in urg_hits]

        # sarcasm: explicit markers, or praise wrapped around a negative event
        sarc = 0.0
        for p, _ in _find(text, L.SARCASM_MARKERS):
            sarc += 1.5
            signals.append(f"sarcasm_marker:{p}")
        events = _find(text, L.NEGATIVE_EVENTS)
        if pos_hits and events:
            first_tokens = re.findall(r"[\wऀ-ॿ']+", text)[:3]
            praise_lead = any(p.split()[0] in first_tokens for p, _ in pos_hits)
            punct_praise = any(re.match(r"[\s]*[,!.…]", text[i + len(p): i + len(p) + 2]) for p, i in pos_hits)
            if praise_lead or punct_praise:
                sarc += 1.5
                signals.append("praise_with_negative_event")
        if sarc:
            neg += 1

        if sarc >= 1.5:
            label = "sarcastic"
        elif urg >= 1:
            label = "urgent"
        elif frus >= 1 and (neg >= 1 or frus >= 1.5):
            label = "frustrated"
        elif neg > pos:
            label = "negative"
        elif pos > neg:
            label = "positive"
        else:
            label = "neutral"

        vec = {"positive": pos, "neutral": 0.6 if not (pos or neg or frus or urg) else 0.2, "negative": neg,
               "frustrated": frus, "urgent": urg, "sarcastic": sarc}
        vec[label] += 1.0
        exps = {k: math.exp(1.6 * v) for k, v in vec.items()}
        z = sum(exps.values())
        probs = {k: round(v / z, 3) for k, v in exps.items()}
        polarity = round(max(-1.0, min(1.0, (pos - neg - frus * 0.5 - sarc * 0.5) / (pos + neg + frus + sarc + 1))), 3)
        if label == "urgent" and polarity >= 0 and (neg or frus):
            polarity = -0.2

        result = SentimentResult(label, probs[label], probs, polarity, signals)

        # conversation history: exponentially decayed negativity
        if history:
            weight, total, negw = 1.0, 0.0, 0.0
            for h in reversed(history):
                weight *= self.decay
                total += weight
                negw += weight * (1.0 if h.is_negative else 0.0)
            result.history_negativity = round(negw / total, 3) if total else 0.0
            if result.is_negative or (label == "neutral" and result.history_negativity >= 0.5):
                result.conversation_label = "negative"
            elif label == "positive" and result.history_negativity < 0.5:
                result.conversation_label = "positive"
            else:
                result.conversation_label = "neutral" if result.history_negativity < 0.5 else "negative"
        else:
            result.conversation_label = "negative" if result.is_negative else ("positive" if label == "positive" else "neutral")
        return result
