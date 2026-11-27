"""Quality gate: accuracy and grounding tests run before activating an update."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from pathlib import Path

import yaml

from ..clock import Clock
from ..config import PROJECT_ROOT, Settings
from ..rag.assistant import KnowledgeAssistant, verify_claims
from ..rag.documents import Document
from ..security.access import Principal

DEFAULT_EVAL = PROJECT_ROOT / "data" / "eval" / "golden_qa.yaml"


@dataclass
class EvalReport:
    accuracy: float
    grounding: float
    total: int
    failures: list[dict] = field(default_factory=list)
    avg_latency_ms: float = 0.0

    def as_dict(self) -> dict:
        return {"accuracy": self.accuracy, "grounding": self.grounding, "total": self.total,
                "avg_latency_ms": self.avg_latency_ms, "failures": self.failures}


def load_cases(path: Path | str | None = None, extra: list[dict] | None = None) -> list[dict]:
    with open(path or DEFAULT_EVAL, encoding="utf-8") as fh:
        cases = yaml.safe_load(fh) or []
    if extra:  # publisher-supplied cases replace cases with the same id
        by_id = {c["id"]: c for c in cases}
        for c in extra:
            by_id[c["id"]] = c
        cases = list(by_id.values())
    return cases


def evaluate(documents: list[Document], settings: Settings, clock: Clock, cases: list[dict]) -> EvalReport:
    ka = KnowledgeAssistant(documents, settings=settings, clock=clock)
    correct, grounded, answered, failures, latencies = 0, 0, 0, [], []
    for case in cases:
        role = case.get("role", "customer")
        t0 = time.perf_counter()
        ans = ka.answer(case["q"], principal=Principal(role, role))
        latencies.append((time.perf_counter() - t0) * 1000)
        text = ans.text.lower()
        problems = []
        if ans.status != case.get("expect", "answered"):
            problems.append(f"status {ans.status} != {case.get('expect')}")
        for kw in case.get("keywords", []):
            if kw.lower() not in text:
                problems.append(f"missing '{kw}'")
        if case.get("sources") and not (ans.cited_doc_ids() & set(case["sources"])):
            problems.append(f"sources {sorted(ans.cited_doc_ids())} not in {case['sources']}")
        for bad in case.get("forbidden", []):
            if bad.lower() in text:
                problems.append(f"forbidden '{bad}' present")
        if problems:
            failures.append({"id": case["id"], "problems": problems})
        else:
            correct += 1
        if ans.status == "answered":
            answered += 1
            _, unsupported = verify_claims(ans.body, ans.evidence, 0.5)
            if ans.citations and not unsupported:
                grounded += 1
            else:
                failures.append({"id": case["id"], "problems": ["ungrounded answer", *unsupported]})
    n = len(cases) or 1
    return EvalReport(round(correct / n, 3), round(grounded / answered, 3) if answered else 1.0, len(cases),
                      failures, round(sum(latencies) / len(latencies), 2) if latencies else 0.0)


def quality_gate(candidate: EvalReport, active: EvalReport | None, settings: Settings) -> tuple[bool, str]:
    q = settings.get("kb_pipeline.quality") or {}
    if candidate.accuracy < q.get("min_accuracy", 0.8):
        return False, f"accuracy {candidate.accuracy} below minimum {q.get('min_accuracy')}"
    if candidate.grounding < q.get("min_grounding", 0.9):
        return False, f"grounding {candidate.grounding} below minimum {q.get('min_grounding')}"
    if active is not None:
        tol = q.get("max_regression", 0.0)
        if candidate.accuracy < active.accuracy - tol:
            return False, f"accuracy would drop from {active.accuracy} to {candidate.accuracy}"
        if candidate.grounding < active.grounding - tol:
            return False, f"grounding would drop from {active.grounding} to {candidate.grounding}"
    return True, "passed"
