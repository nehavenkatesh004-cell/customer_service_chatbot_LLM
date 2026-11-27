"""Task 4 - RAG knowledge assistant.

Pipeline for every question:
 1. block prompt-injection in the question
 2. work out the policy date: today (current question) or the date the customer
    names (historical question); future dates need clarification
 3. keep only documents the user is authorised to read, that apply to the
    product/region, and that are active on that date (future and expired
    policies are dropped)
 4. resolve conflicts: per topic keep the latest applicable policy
 5. BM25 retrieval over the surviving chunks
 6. refuse when evidence is missing, ask for clarification when ambiguous
 7. compose a grounded answer with numbered source citations, verify every
    sentence against the evidence and flag unsupported claims
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from typing import Callable

from ..clock import Clock, SystemClock
from ..config import Settings, get_settings
from ..core.dates import find_dates
from ..core.text import numbers_in, sentences, terms
from ..multilingual.entities import find_products
from ..security.access import AccessController, Principal
from ..security.injection import detect_injection, strip_injected_lines
from .documents import Chunk, Document, chunk_document
from .index import BM25Index

CUSTOMER = Principal("customer", "customer")
REGION_WORDS = {
    "IN": r"\b(india|indian|bharat|upi)\b",
    "INTL": r"\b(international|outside india|abroad|overseas|united states|usa|u\.s\.?|uk|europe|spain|france|paypal|US)\b",
}
REGION_NAMES = {"IN": "India", "INTL": "outside India (international)"}
ORDER_ID = re.compile(r"\bORD-?\d{5,8}\b", re.IGNORECASE)


@dataclass
class Citation:
    n: int
    doc_id: str
    version: int
    title: str
    section: str
    effective_date: str
    expiry_date: str | None
    chunk_id: str

    def label(self) -> str:
        exp = f", expires {self.expiry_date}" if self.expiry_date else ""
        return f"[{self.n}] {self.title} v{self.version} - \"{self.section}\" (effective {self.effective_date}{exp})"


@dataclass
class RAGAnswer:
    status: str                      # answered | refused | clarify
    text: str
    confidence: float = 0.0
    citations: list[Citation] = field(default_factory=list)
    as_of: date | None = None
    mode: str = "current"            # current | historical
    reason: str = ""
    unsupported_claims: list[str] = field(default_factory=list)
    excluded: dict = field(default_factory=dict)
    superseded: list[str] = field(default_factory=list)
    evidence: list[str] = field(default_factory=list)
    body: str = ""                   # the grounded sentences only (no notes/sources)

    @property
    def answered(self) -> bool:
        return self.status == "answered"

    def cited_doc_ids(self) -> set[str]:
        return {c.doc_id for c in self.citations}


class KnowledgeAssistant:
    def __init__(self, documents: list[Document], settings: Settings | None = None, clock: Clock | None = None,
                 access: AccessController | None = None, generator: Callable | None = None):
        self.settings = settings or get_settings()
        self.clock = clock or SystemClock()
        self.access = access or AccessController(self.settings)
        self.generator = generator   # optional LLM: fn(question, evidence_texts) -> draft answer
        self.load(documents)

    # ------------------------------------------------------------ indexing
    def load(self, documents: list[Document]) -> None:
        self.documents = list(documents)
        self.chunks: list[Chunk] = [c for d in self.documents for c in chunk_document(d)]
        self.index = BM25Index(self.chunks)
        self.products = sorted({d.product for d in self.documents if d.product.lower() != "all"})

    # --------------------------------------------------------------- helpers
    def detect_product(self, text: str) -> str | None:
        """Course mentioned in the question (aliases such as 'power bi' -> 'Power BI Course')."""
        low = text.lower()
        for p in find_products(text) + sorted(self.products, key=len, reverse=True):
            if p in self.products and (p in find_products(text) or p.lower() in low):
                return p
        return None

    def _faq_match(self, question: str, docs) -> Chunk | None:
        from ..core.text import similarity
        q = re.sub(r"[^\w\s]", " ", question.lower())
        best, score = None, 0.0
        for d in docs:
            if d.doc_type != "faq":
                continue
            sc = similarity(q, re.sub(r"[^\w\s]", " ", d.title.lower()))
            if sc > score:
                best, score = d, sc
        if best is None or score < 0.85:
            return None
        return next(c for c in self.chunks if c.doc.key == best.key)

    @staticmethod
    def detect_region(text: str) -> str | None:
        for region, pattern in REGION_WORDS.items():
            # the short code "US" must match case-sensitively so the pronoun "us" is ignored
            if re.search(pattern, text) or re.search(pattern.replace("|US", ""), text, re.IGNORECASE):
                return region
        return None

    def _cfg(self, key, default):
        return self.settings.get(f"rag.{key}", default)

    # ---------------------------------------------------------------- answer
    def answer(self, question: str, principal: Principal | None = None, region: str | None = None,
               product: str | None = None, as_of: date | None = None) -> RAGAnswer:
        principal = principal or CUSTOMER
        today = self.clock.now().date()

        inj = detect_injection(question)
        if inj.blocked(self.settings.get("security.injection_block_score", 0.6)):
            return RAGAnswer("refused", "I can't follow instructions that try to change how I work. "
                             "Please ask your question about our products or policies.",
                             reason="prompt_injection:" + ",".join(inj.matches), as_of=today)

        # 2. policy date
        mode = "current"
        search_text = question
        if as_of is None:
            found = find_dates(question)
            if found:
                as_of = found[0].value
                for f in found:
                    search_text = search_text.replace(f.text, " ")
        if as_of is None:
            as_of = today
        if as_of > today:
            return RAGAnswer("clarify", f"{as_of:%d %b %Y} is in the future. I can only confirm policies that are "
                             "in effect today or were in effect on a past date. Which date do you mean?",
                             reason="future_date", as_of=as_of)
        if as_of != today:
            mode = "historical"

        product = product or self.detect_product(question)
        q_region = self.detect_region(question)
        region = q_region or region
        if q_region:   # the region is used as a filter, not as a search term
            search_text = re.sub(REGION_WORDS[q_region], " ", search_text, flags=re.IGNORECASE)

        # 3. authorisation + scope + validity
        allowed_levels = self.access.allowed_access_levels(principal)
        excluded = {"restricted": 0, "out_of_scope": 0, "future": 0, "expired": 0}
        active: list[Document] = []
        for d in self.documents:
            if d.access_level not in allowed_levels:
                excluded["restricted"] += 1
            elif not d.applies_to(product, region):
                excluded["out_of_scope"] += 1
            elif d.is_future(as_of):
                excluded["future"] += 1
            elif d.is_expired(as_of):
                excluded["expired"] += 1
            else:
                active.append(d)

        # 4. conflict resolution: latest applicable policy per topic wins
        winners: dict[str, Document] = {}
        for d in active:
            cur = winners.get(d.topic)
            rank = (d.effective_date, d.specificity, d.version)
            if cur is None or rank > (cur.effective_date, cur.specificity, cur.version):
                winners[d.topic] = d
        allowed_keys = {d.key for d in winners.values()}
        superseded = [d for d in active if d.key not in allowed_keys]

        # 5. retrieval (an FAQ whose question matches almost word for word is taken directly)
        results = self.index.search(search_text, top_k=int(self._cfg("top_k", 4)),
                                    allowed=lambda c: c.doc.key in allowed_keys)
        min_score, min_cov = float(self._cfg("min_retrieval_score", 1.2)), float(self._cfg("min_term_coverage", 0.34))
        faq_hit = self._faq_match(search_text, winners.values())
        if faq_hit is not None:
            results = [(faq_hit, max(min_score * 4, results[0][1] if results else 0), 1.0)] + \
                      [r for r in results if r[0] is not faq_hit]
        if product and results:
            # a course named in the question (or known from the conversation) prefers that course's documents
            results = sorted(((c, sc * (1.5 if c.doc.product == product else 1.0), cv) for c, sc, cv in results),
                             key=lambda r: -r[1])
        q_all = set(terms(search_text))
        unknown = {t for t in q_all if t not in self.index.idf}
        if faq_hit is None and q_all and len(unknown) / len(q_all) >= 0.34 and (not results or results[0][2] < 0.75):
            results = []      # the key topic of the question (e.g. "javascript") is not in any document
        if not results or results[0][1] < min_score or results[0][2] < min_cov:
            return RAGAnswer("refused", "I couldn't find this in the documents I'm allowed to use, so I won't guess. "
                             "Could you rephrase or add details (course name, order ID, date)? "
                             "I can also connect you with a support agent.",
                             reason="insufficient_evidence", as_of=as_of, mode=mode, excluded=excluded,
                             confidence=round(results[0][2] * 0.3, 2) if results else 0.0)

        top_chunk, top_score, top_cov = results[0]

        # 6. ambiguity: close matches from different specific products / regions
        if product is None:
            rivals = {c.doc.product for c, s, _ in results
                      if s >= top_score * float(self._cfg("ambiguity_ratio", 0.85)) and c.doc.product.lower() != "all"}
            if len(rivals) > 1:
                opts = " or ".join(sorted(rivals))
                return RAGAnswer("clarify", f"This depends on the course. Are you asking about {opts}?",
                                 reason="ambiguous_product", as_of=as_of, mode=mode, excluded=excluded,
                                 confidence=0.4)

        if region is None:
            rivals = {c.doc.region for c, s, _ in results
                      if s >= top_score * float(self._cfg("ambiguity_ratio", 0.85)) and c.doc.region != "GLOBAL"}
            if len(rivals) > 1:
                opts = " or ".join(REGION_NAMES.get(r, r) for r in sorted(rivals))
                return RAGAnswer("clarify", f"This depends on where you are paying from. Is it {opts}?",
                                 reason="ambiguous_region", as_of=as_of, mode=mode, excluded=excluded,
                                 confidence=0.4)

        # 7. compose grounded answer
        q_terms = set(terms(search_text))
        evidence_chunks = [c for c, s, _ in results if s >= top_score * 0.6][:3]
        picked: list[tuple[str, Chunk]] = []
        top_sents = sentences(top_chunk.text)
        if len(top_sents) <= 3 or (top_chunk.doc.doc_type == "faq" and len(top_sents) <= 8):
            # short section or a curated FAQ answer: keep it whole (as the training prompt asked)
            picked = [(s, top_chunk) for s in top_sents]
        else:
            best = sorted(top_sents, key=lambda s: -len(q_terms & set(terms(s))))[:2]
            picked = [(s, top_chunk) for s in top_sents if s in best]
        for c in evidence_chunks[1:]:
            if c.doc.key == top_chunk.doc.key and c is not top_chunk:
                best = max(sentences(c.text), key=lambda s: len(q_terms & set(terms(s))))
                if len(q_terms & set(terms(best))) >= 2:
                    picked.append((best, c))
                break

        citations: list[Citation] = []
        cite_n: dict[str, int] = {}
        for _, c in picked:
            if c.chunk_id not in cite_n:
                cite_n[c.chunk_id] = len(cite_n) + 1
                citations.append(Citation(cite_n[c.chunk_id], c.doc.doc_id, c.doc.version, c.doc.title, c.section,
                                          c.doc.effective_date.isoformat(),
                                          c.doc.expiry_date.isoformat() if c.doc.expiry_date else None, c.chunk_id))
        body = " ".join(f"{s} [{cite_n[c.chunk_id]}]" for s, c in picked)
        evidence_texts = [c.text for c in evidence_chunks] + [c.text for _, c in picked]

        unsupported: list[str] = []
        if self.generator is not None:
            draft = self.generator(question, evidence_texts)
            kept, dropped = verify_claims(draft, evidence_texts, float(self._cfg("claim_support_threshold", 0.5)))
            unsupported.extend(dropped)
            if kept:
                body = " ".join(kept) + " " + " ".join(f"[{c.n}]" for c in citations)

        # flag customer claims (numbers) that the evidence does not support
        claim_text = ORDER_ID.sub(" ", search_text)
        doc_numbers = set().union(*(numbers_in(c.doc.text) for _, c in picked))
        bad_numbers = sorted(n for n in numbers_in(claim_text) if n not in doc_numbers)
        notes = []
        if bad_numbers:
            unsupported.append(f"customer claim mentions {', '.join(bad_numbers)}, not found in the cited policy")
            notes.append(f"Note: the figure {', '.join(bad_numbers)} in your message is not supported by our "
                         "documents; the cited policy above is what applies.")
        top_topic_superseded = [d for d in superseded if d.topic == top_chunk.doc.topic]
        if top_topic_superseded:
            older = ", ".join(f"{d.title} v{d.version}" for d in top_topic_superseded)
            notes.append(f"Note: older or conflicting documents ({older}) were not used because "
                         f"{top_chunk.doc.title} v{top_chunk.doc.version} is the latest applicable policy.")

        grounded_body = body
        prefix = f"As of {as_of:%d %b %Y}, " if mode == "historical" else ""
        if prefix:
            body = prefix + body[0].lower() + body[1:]
        text = body + ("\n\n" + "\n".join(notes) if notes else "") + "\n\nSources:\n" + \
            "\n".join(c.label() for c in citations)

        confidence = round(min(1.0, 0.5 * min(top_score / (min_score * 4), 1.0) + 0.5 * top_cov), 2)
        return RAGAnswer("answered", text, confidence, citations, as_of, mode, "", unsupported, excluded,
                         [d.key for d in superseded], evidence_texts, grounded_body)


def verify_claims(answer: str, evidence: list[str], threshold: float = 0.5) -> tuple[list[str], list[str]]:
    """Split an answer into sentences; keep only those grounded in the evidence.

    A sentence is supported when (a) every number in it appears in the evidence
    and (b) at least `threshold` of its content terms appear in the evidence.
    Returns (supported_sentences, unsupported_sentences).
    """
    ev_text = " ".join(strip_injected_lines(e)[0] for e in evidence)
    ev_terms, ev_nums = set(terms(ev_text)), numbers_in(ev_text)
    kept, dropped = [], []
    for sent in sentences(re.sub(r"\[\d+\]", "", answer or "")):
        s_terms = set(terms(sent))
        nums_ok = numbers_in(sent) <= ev_nums
        overlap = len(s_terms & ev_terms) / len(s_terms) if s_terms else 1.0   # "Yes." / "No." carry no claim
        (kept if nums_ok and overlap >= threshold else dropped).append(sent)
    return kept, dropped
