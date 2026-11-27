"""Monitoring: latency, failures, confidence and escalations, plus alerts.

Metrics are kept in a rolling window in memory and appended (masked) to
logs/metrics.jsonl so they survive restarts and can be charted in the UI.
"""
from __future__ import annotations

import json
import statistics
import threading
from collections import deque
from datetime import datetime
from pathlib import Path

from ..config import Settings, get_settings
from ..security.masking import mask_obj


class Monitor:
    def __init__(self, settings: Settings | None = None, log_path: Path | str | None = None):
        self.settings = settings or get_settings()
        size = int(self.settings.get("monitoring.window_size", 200))
        self.requests: deque[dict] = deque(maxlen=size)
        self.events: deque[dict] = deque(maxlen=size * 5)
        self.alerts: list[dict] = []
        self._lock = threading.Lock()
        self.log_path = Path(log_path) if log_path else None
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)

    # ---------------------------------------------------------------- record
    def record_request(self, latency_ms: float, ok: bool = True, confidence: float | None = None,
                       escalated: bool = False, component: str = "chat", detail: str = "") -> None:
        row = {"time": datetime.now().isoformat(timespec="seconds"), "component": component,
               "latency_ms": round(latency_ms, 1), "ok": ok, "confidence": confidence,
               "escalated": escalated, "detail": detail}
        with self._lock:
            self.requests.append(row)
        self._write({"type": "request", **row})
        self._check_alerts()

    def record_event(self, kind: str, data: dict | None = None) -> None:
        row = {"time": datetime.now().isoformat(timespec="seconds"), "kind": kind, "data": data or {}}
        with self._lock:
            self.events.append(row)
        self._write({"type": "event", **row})
        if kind in {"update_failed", "update_rejected", "rollback", "unauthorised_access", "service_outage"}:
            self._alert(kind, data or {})

    # --------------------------------------------------------------- summary
    def summary(self) -> dict:
        with self._lock:
            rows = list(self.requests)
            events = list(self.events)
        lat = [r["latency_ms"] for r in rows]
        conf = [r["confidence"] for r in rows if r["confidence"] is not None]
        n = len(rows)
        counts: dict[str, int] = {}
        for e in events:
            counts[e["kind"]] = counts.get(e["kind"], 0) + 1
        return {
            "requests": n,
            "p50_latency_ms": round(statistics.median(lat), 1) if lat else 0.0,
            "p95_latency_ms": round(_pct(lat, 95), 1) if lat else 0.0,
            "failure_rate": round(sum(1 for r in rows if not r["ok"]) / n, 3) if n else 0.0,
            "avg_confidence": round(sum(conf) / len(conf), 3) if conf else None,
            "escalation_rate": round(sum(1 for r in rows if r["escalated"]) / n, 3) if n else 0.0,
            "events": counts,
            "alerts": len(self.alerts),
        }

    # ---------------------------------------------------------------- alerts
    def _check_alerts(self) -> None:
        s = self.summary()
        a = self.settings.get("monitoring.alerts") or {}
        if s["requests"] < 5:
            return
        if s["p95_latency_ms"] > a.get("p95_latency_ms", 1e9):
            self._alert("high_latency", {"p95_latency_ms": s["p95_latency_ms"]}, dedupe=True)
        if s["failure_rate"] > a.get("failure_rate", 1):
            self._alert("high_failure_rate", {"failure_rate": s["failure_rate"]}, dedupe=True)
        if s["avg_confidence"] is not None and s["avg_confidence"] < a.get("min_avg_confidence", 0):
            self._alert("low_confidence", {"avg_confidence": s["avg_confidence"]}, dedupe=True)
        if s["escalation_rate"] > a.get("escalation_rate", 1):
            self._alert("high_escalation_rate", {"escalation_rate": s["escalation_rate"]}, dedupe=True)

    def _alert(self, kind: str, data: dict, dedupe: bool = False) -> None:
        if dedupe and self.alerts and self.alerts[-1]["kind"] == kind:
            return
        alert = {"time": datetime.now().isoformat(timespec="seconds"), "kind": kind, "data": mask_obj(data)}
        self.alerts.append(alert)
        self._write({"type": "alert", **alert})

    def _write(self, row: dict) -> None:
        if not self.log_path:
            return
        with open(self.log_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(mask_obj(row), default=str) + "\n")


def _pct(values: list[float], pct: float) -> float:
    vals = sorted(values)
    if not vals:
        return 0.0
    k = (len(vals) - 1) * pct / 100
    lo, hi = int(k), min(int(k) + 1, len(vals) - 1)
    return vals[lo] + (vals[hi] - vals[lo]) * (k - lo)
