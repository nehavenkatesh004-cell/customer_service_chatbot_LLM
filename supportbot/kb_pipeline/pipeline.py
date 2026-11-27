"""Task 1 - knowledge-base update pipeline.

Store layout (data/kb_store by default):
  versions/v0001/docs/*.md     immutable snapshot of every version
  versions/v0001/manifest.json metadata, quality report, status
  active.json                  {"active": "v0003", "previous": "v0002", "history": [...]}
  state.json                   sha256 of every incoming file already processed
  quarantine/                  invalid files + <name>.reason.json
  audit.jsonl                  every pipeline action (masked)
"""
from __future__ import annotations

import hashlib
import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

import yaml

from ..clock import Clock, SystemClock
from ..config import Settings, get_settings
from ..core.monitoring import Monitor
from ..core.text import similarity
from ..rag.documents import (Document, DocumentError, faq_rows, load_directory, parse_document, to_markdown)
from ..security.access import AccessController, Principal
from ..security.injection import detect_injection
from ..security.masking import mask_obj
from .quality import evaluate, load_cases, quality_gate


class SourceUnavailable(RuntimeError):
    """Raised when the document source cannot be reached (retryable)."""


@dataclass
class BuildResult:
    status: str                    # no_changes | approved | rejected
    version: str | None = None
    added: list[str] = field(default_factory=list)
    skipped_unchanged: list[str] = field(default_factory=list)
    duplicates: list[dict] = field(default_factory=list)
    quarantined: list[dict] = field(default_factory=list)
    quality: dict | None = None
    baseline_quality: dict | None = None
    reason: str = ""

    def as_dict(self) -> dict:
        return self.__dict__.copy()


class KnowledgeBasePipeline:
    EVAL_FILE = "eval_cases.yaml"

    def __init__(self, settings: Settings | None = None, clock: Clock | None = None,
                 access: AccessController | None = None, monitor: Monitor | None = None,
                 incoming_dir: Path | str | None = None, store_dir: Path | str | None = None,
                 source_dir: Path | str | None = None, source_check: Callable[[], bool] | None = None,
                 eval_cases_path: Path | str | None = None, faq_csv: Path | str | None = None):
        self.settings = settings or get_settings()
        self.clock = clock or SystemClock()
        self.monitor = monitor or Monitor(self.settings)
        self.access = access or AccessController(self.settings, monitor=self.monitor)
        self.incoming = Path(incoming_dir) if incoming_dir else self.settings.path("kb_pipeline.incoming_dir")
        self.store = Path(store_dir) if store_dir else self.settings.path("kb_pipeline.store_dir")
        self.source_dir = Path(source_dir) if source_dir else self.settings.path("kb_pipeline.source_dir")
        self.faq_csv = Path(faq_csv) if faq_csv else self.settings.path("kb_pipeline.faq_csv")
        self.source_check = source_check
        self.eval_cases_path = eval_cases_path
        for sub in ("versions", "quarantine"):
            (self.store / sub).mkdir(parents=True, exist_ok=True)
        self._docs_cache: dict[str, list[Document]] = {}

    # ------------------------------------------------------------ state io
    def _read_json(self, name: str, default):
        p = self.store / name
        return json.loads(p.read_text()) if p.exists() else default

    def _write_json(self, name: str, data) -> None:
        tmp = self.store / (name + ".tmp")
        tmp.write_text(json.dumps(data, indent=2, default=str))
        tmp.replace(self.store / name)   # atomic swap

    def _audit(self, action: str, principal: Principal | None, **data) -> None:
        row = {"time": self.clock.now().isoformat(timespec="seconds"), "action": action,
               "user": principal.user if principal else "system", **data}
        with open(self.store / "audit.jsonl", "a", encoding="utf-8") as fh:
            fh.write(json.dumps(mask_obj(row), default=str) + "\n")

    def _principal(self, who) -> Principal:
        return who if isinstance(who, Principal) else self.access.authenticate(who)

    # ------------------------------------------------------------- queries
    @property
    def pointer(self) -> dict:
        return self._read_json("active.json", {"active": None, "previous": None, "history": []})

    @property
    def active_version(self) -> str | None:
        return self.pointer.get("active")

    def versions(self) -> list[dict]:
        out = []
        for d in sorted((self.store / "versions").glob("v*")):
            m = json.loads((d / "manifest.json").read_text())
            out.append({k: m.get(k) for k in ("version", "status", "created_at", "parent", "added", "quality", "reason")})
        return out

    def documents(self, version: str | None = None) -> list[Document]:
        version = version or self.active_version
        if not version:
            return []
        if version not in self._docs_cache:
            self._docs_cache[version] = load_directory(self.store / "versions" / version / "docs")
        return self._docs_cache[version]

    def _next_version(self) -> str:
        nums = [int(p.name[1:]) for p in (self.store / "versions").glob("v*") if p.name[1:].isdigit()]
        return f"v{(max(nums) if nums else 0) + 1:04d}"

    # ----------------------------------------------------------- bootstrap
    def bootstrap(self, who=None) -> str:
        """Create v0001 from the seed knowledge base if no version is active."""
        if self.active_version:
            return self.active_version
        principal = self.access.require(who or self.settings.get("kb_pipeline.service_token"), "kb:update")
        version = self._next_version()
        vdir = self.store / "versions" / version / "docs"
        vdir.mkdir(parents=True)
        for p in sorted(self.source_dir.glob("*.md")):
            parse_document(p.read_text(encoding="utf-8"), p.name)   # validate
            shutil.copy2(p, vdir / p.name)
        if self.faq_csv and self.faq_csv.exists():                   # the training project's FAQ dataset
            docs, _ = faq_rows(self.faq_csv.read_bytes(), self.faq_csv.name)
            for d in docs:
                (vdir / f"{d.doc_id}__v{d.version}.md").write_text(to_markdown(d), encoding="utf-8")
        self._write_manifest(version, "active", None, [p.name for p in vdir.glob("*.md")], None, "bootstrap")
        self._write_json("active.json", {"active": version, "previous": None,
                                         "history": [{"version": version, "at": self.clock.now().isoformat(), "action": "bootstrap"}]})
        self._audit("bootstrap", principal, version=version)
        return version

    def _write_manifest(self, version, status, parent, added, quality, reason, extra=None):
        manifest = {"version": version, "status": status, "parent": parent, "added": added,
                    "quality": quality, "reason": reason, "created_at": self.clock.now().isoformat(timespec="seconds"),
                    **(extra or {})}
        (self.store / "versions" / version / "manifest.json").write_text(json.dumps(manifest, indent=2, default=str))

    def _set_status(self, version: str, status: str, **extra) -> None:
        p = self.store / "versions" / version / "manifest.json"
        m = json.loads(p.read_text())
        m.update(status=status, **extra)
        p.write_text(json.dumps(m, indent=2, default=str))

    # ---------------------------------------------------------- the build
    def build_candidate(self, who=None) -> BuildResult:
        principal = self.access.require(who or self.settings.get("kb_pipeline.service_token"), "kb:update")
        if self.source_check is not None and not self.source_check():
            self.monitor.record_event("service_outage", {"source": str(self.incoming)})
            raise SourceUnavailable("document source unavailable")
        if not self.incoming.exists():
            self.monitor.record_event("service_outage", {"source": str(self.incoming)})
            raise SourceUnavailable(f"incoming folder {self.incoming} not reachable")
        if not self.active_version:
            self.bootstrap(principal)

        cfg = self.settings.get("kb_pipeline") or {}
        state = self._read_json("state.json", {"processed": {}})
        active_docs = self.documents()
        by_key = {d.key: d for d in active_docs}
        by_hash = {d.content_hash: d for d in active_docs}
        result = BuildResult("no_changes")
        accepted: list[tuple[Path, Document]] = []
        batch_hashes: dict[str, str] = {}
        extra_cases = None

        for path, raw_bytes, item in self._incoming_items(state, result, cfg):
            if item == "eval":
                extra_cases = yaml.safe_load(raw_bytes.decode("utf-8")) or []
                continue
            if isinstance(item, Document):
                doc, reason = item, ""
            else:
                doc, reason = None, item
            if not reason:
                inj = detect_injection(doc.text + "\n" + "\n".join(doc.removed_injections))
                if inj.blocked(self.settings.get("security.injection_block_score", 0.6)):
                    reason = "prompt injection detected: " + "; ".join(inj.flagged_lines[:2])
            if reason:
                self._quarantine(path, raw_bytes, reason, result)
                continue
            # ---- duplicates / conflicts
            h = doc.content_hash
            if doc.key in by_key:
                if by_key[doc.key].content_hash == h:
                    result.duplicates.append({"file": path.name, "type": "exact", "of": doc.key})
                else:
                    self._quarantine(path, raw_bytes, f"version conflict: {doc.key} already exists with different "
                                     "content (increase the version number)", result)
                continue
            dup_of = by_hash.get(h) or (by_key.get(batch_hashes[h]) if h in batch_hashes else None)
            if dup_of is not None or h in batch_hashes:
                result.duplicates.append({"file": path.name, "type": "exact",
                                          "of": dup_of.key if dup_of else batch_hashes[h]})
                continue
            near = self._near_duplicate(doc, active_docs + [d for _, d in accepted], cfg)
            if near:
                result.duplicates.append({"file": path.name, "type": "near", "of": near})
                continue
            batch_hashes[h] = doc.key
            by_key[doc.key] = doc
            accepted.append((path, doc))

        self._write_json("state.json", state)
        if not accepted:
            self._audit("build", principal, status="no_changes", quarantined=len(result.quarantined),
                        duplicates=len(result.duplicates))
            return result

        # ---- candidate version
        version = self._next_version()
        parent = self.active_version
        vdir = self.store / "versions" / version / "docs"
        shutil.copytree(self.store / "versions" / parent / "docs", vdir)
        for path, doc in accepted:
            (vdir / f"{doc.doc_id}__v{doc.version}.md").write_text(to_markdown(doc), encoding="utf-8")
        result.version = version
        result.added = [d.key for _, d in accepted]

        # ---- quality gate
        cases = load_cases(self.eval_cases_path, extra_cases)
        cand_docs = load_directory(vdir)
        cand_report = evaluate(cand_docs, self.settings, self.clock, cases)
        base_report = evaluate(active_docs, self.settings, self.clock, cases)
        ok, why = quality_gate(cand_report, base_report, self.settings)
        result.quality, result.baseline_quality, result.reason = cand_report.as_dict(), base_report.as_dict(), why
        result.status = "approved" if ok else "rejected"
        self._write_manifest(version, result.status, parent, result.added, result.quality, why,
                             {"baseline": base_report.as_dict()})
        self._audit("build", principal, version=version, status=result.status, reason=why, added=result.added)
        if not ok:
            self.monitor.record_event("update_rejected", {"version": version, "reason": why})
        return result

    def _incoming_items(self, state: dict, result: BuildResult, cfg: dict):
        """Yield (path, raw_bytes, Document | error-reason | "eval") for every new or modified input.

        A .csv file is a batch of FAQ rows (same format as dataset/dataset.csv): each row is checked
        on its own, so one bad row is quarantined without blocking the rest of the batch.
        """
        for path in sorted(p for p in self.incoming.iterdir() if p.is_file() and not p.name.startswith(".")):
            raw = path.read_bytes()
            sha = hashlib.sha256(raw).hexdigest()
            if state["processed"].get(path.name) == sha:
                result.skipped_unchanged.append(path.name)          # only new or modified files
                continue
            state["processed"][path.name] = sha
            if path.name == self.EVAL_FILE:
                yield path, raw, "eval"
                continue
            reason = self._validate(path, raw, cfg)
            if reason:
                yield path, raw, reason
                continue
            if path.suffix.lower() == ".csv":
                try:
                    docs, invalid = faq_rows(raw, path.name)
                except DocumentError as exc:
                    yield path, raw, f"invalid FAQ file: {exc}"
                    continue
                for bad in invalid:
                    yield Path(f"{path.stem}_row{bad['row']}.csv"), raw, f"row {bad['row']}: {bad['reason']}"
                for d in docs:
                    # an existing question with a changed answer becomes the next version of that FAQ
                    current = [x for x in self.documents() if x.doc_id == d.doc_id]
                    if current:
                        latest = max(current, key=lambda x: x.version)
                        if latest.content_hash != d.content_hash:
                            d.version = latest.version + 1
                            d.effective_date = self.clock.now().date()
                        else:
                            d.version = latest.version
                    row_path = Path(f"{path.name}#{d.source.split('#')[-1]}")
                    yield row_path, to_markdown(d).encode("utf-8"), d
                continue
            try:
                yield path, raw, parse_document(raw.decode("utf-8"), path.name, cfg.get("required_metadata"))
            except DocumentError as exc:
                yield path, raw, f"invalid document: {exc}"

    def _validate(self, path: Path, raw: bytes, cfg: dict) -> str:
        if path.suffix.lower() not in cfg.get("allowed_extensions", [".md", ".txt"]):
            return f"unsupported file type {path.suffix or '(none)'}"
        if len(raw) > cfg.get("max_file_bytes", 1_000_000):
            return "file too large"
        if not raw.strip():
            return "empty file"
        if b"\x00" in raw[:4096]:
            return "binary content"
        try:
            raw.decode("utf-8")
        except UnicodeDecodeError:
            if path.suffix.lower() != ".csv":           # FAQ exports are often Windows-1252
                return "not valid UTF-8 text"
        return ""

    def _near_duplicate(self, doc: Document, pool: list[Document], cfg: dict) -> str | None:
        thr = cfg.get("near_duplicate_threshold", 0.9)
        for other in pool:
            if other.doc_id == doc.doc_id:
                continue   # a new version of the same document is not a duplicate
            if similarity(doc.text, other.text) >= thr:
                return other.key
        return None

    def _quarantine(self, path: Path, raw: bytes, reason: str, result: BuildResult) -> None:
        stamp = self.clock.now().strftime("%Y%m%dT%H%M%S")
        target = self.store / "quarantine" / f"{stamp}__{path.name.replace('#', '_')}"
        target.write_bytes(raw)
        (target.parent / (target.name + ".reason.json")).write_text(json.dumps(
            {"file": path.name, "reason": reason, "at": self.clock.now().isoformat()}, indent=2))
        result.quarantined.append({"file": path.name, "reason": reason})
        self.monitor.record_event("quarantined", {"file": path.name, "reason": reason})

    # ---------------------------------------------- activation & rollback
    def activate(self, version: str, who=None) -> None:
        principal = self.access.require(who or self.settings.get("kb_pipeline.service_token"), "kb:approve")
        manifest = json.loads((self.store / "versions" / version / "manifest.json").read_text())
        if manifest["status"] not in ("approved", "rolled_back", "superseded", "active"):
            raise ValueError(f"{version} is {manifest['status']} and cannot be activated")
        ptr = self.pointer
        if ptr["active"] and ptr["active"] != version:
            self._set_status(ptr["active"], "superseded")
        ptr["history"].append({"version": version, "at": self.clock.now().isoformat(), "action": "activate",
                               "by": principal.user})
        self._write_json("active.json", {"active": version, "previous": ptr["active"], "history": ptr["history"]})
        self._set_status(version, "active")
        self._audit("activate", principal, version=version)
        self.monitor.record_event("activated", {"version": version})

    def rollback(self, who=None, to_version: str | None = None, reason: str = "manual") -> str:
        principal = self.access.require(who or self.settings.get("kb_pipeline.service_token"), "kb:rollback")
        ptr = self.pointer
        target = to_version or ptr.get("previous")
        if not target:
            raise ValueError("no previous version to roll back to")
        bad = ptr["active"]
        if bad:
            self._set_status(bad, "rolled_back", rollback_reason=reason)
        ptr["history"].append({"version": target, "at": self.clock.now().isoformat(), "action": "rollback",
                               "from": bad, "reason": reason, "by": principal.user})
        prev = self._previous_good(target)
        self._write_json("active.json", {"active": target, "previous": prev, "history": ptr["history"]})
        self._set_status(target, "active")
        self._audit("rollback", principal, from_version=bad, to_version=target, reason=reason)
        self.monitor.record_event("rollback", {"from": bad, "to": target, "reason": reason})
        return target

    def _previous_good(self, version: str) -> str | None:
        for h in reversed(self.pointer["history"]):
            if h["action"] in ("activate", "bootstrap") and h["version"] != version:
                st = json.loads((self.store / "versions" / h["version"] / "manifest.json").read_text())["status"]
                if st != "rolled_back":
                    return h["version"]
        return None
