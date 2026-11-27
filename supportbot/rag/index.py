"""BM25 retrieval over document chunks (pure Python, no external services)."""
from __future__ import annotations

import math
from collections import Counter

from ..core.text import terms
from .documents import Chunk


class BM25Index:
    def __init__(self, chunks: list[Chunk], k1: float = 1.4, b: float = 0.75):
        self.chunks = chunks
        self.k1, self.b = k1, b
        self.doc_terms = [Counter(terms(c.section + " " + c.text)) for c in chunks]
        self.doc_bigrams = [_bigrams(c.section + " " + c.text) for c in chunks]
        self.lengths = [sum(t.values()) for t in self.doc_terms]
        self.avg_len = (sum(self.lengths) / len(self.lengths)) if self.lengths else 0.0
        df: Counter = Counter()
        for t in self.doc_terms:
            df.update(t.keys())
        n = len(chunks)
        self.idf = {term: math.log(1 + (n - f + 0.5) / (f + 0.5)) for term, f in df.items()}

    def search(self, query: str, top_k: int = 5, allowed=None) -> list[tuple[Chunk, float, float]]:
        """Return (chunk, score, query-term coverage) sorted by score."""
        q_terms = list(dict.fromkeys(terms(query)))
        q_bigrams = _bigrams(query)
        if not q_terms:
            return []
        results = []
        for i, chunk in enumerate(self.chunks):
            if allowed is not None and not allowed(chunk):
                continue
            tf = self.doc_terms[i]
            score, hit = 0.0, 0
            for term in q_terms:
                f = tf.get(term, 0)
                if not f:
                    continue
                hit += 1
                norm = f + self.k1 * (1 - self.b + self.b * self.lengths[i] / (self.avg_len or 1))
                score += self.idf.get(term, 0) * f * (self.k1 + 1) / norm
            # phrase bonus: adjacent query words appearing adjacently in the chunk
            score += 1.0 * len(q_bigrams & self.doc_bigrams[i])
            if score > 0:
                results.append((chunk, score, hit / len(q_terms)))
        results.sort(key=lambda r: r[1], reverse=True)
        return results[:top_k]


def _bigrams(text: str) -> set[tuple[str, str]]:
    toks = terms(text, expand_synonyms=False)
    return set(zip(toks, toks[1:]))
