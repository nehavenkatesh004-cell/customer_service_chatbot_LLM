"""Knowledge-base documents: metadata parsing, validation and chunking.

Each document is a Markdown/text file with YAML front matter carrying:
doc_id, title, version, product, region, access_level, effective_date,
expiry_date (optional), doc_type and topic.
"""
from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

import yaml

from ..core.dates import parse_iso
from ..security.injection import strip_injected_lines

ACCESS_LEVELS = ["public", "customer", "internal", "restricted"]
REQUIRED = ["doc_id", "title", "version", "product", "region", "access_level", "effective_date"]
FRONT_MATTER = re.compile(r"^---\s*\n(.*?)\n---\s*\n?(.*)$", re.DOTALL)


class DocumentError(ValueError):
    """Raised for invalid documents. The pipeline quarantines these."""


@dataclass
class Document:
    doc_id: str
    title: str
    version: int
    product: str
    region: str
    access_level: str
    effective_date: date
    expiry_date: date | None
    doc_type: str
    topic: str
    text: str
    source: str = ""
    removed_injections: list[str] = field(default_factory=list)

    @property
    def key(self) -> str:
        return f"{self.doc_id}@v{self.version}"

    @property
    def content_hash(self) -> str:
        return hashlib.sha256(normalise_for_hash(self.text).encode()).hexdigest()

    def active_on(self, day: date) -> bool:
        """Effective date inclusive, expiry date inclusive (last valid day)."""
        if day < self.effective_date:
            return False
        return self.expiry_date is None or day <= self.expiry_date

    def is_future(self, day: date) -> bool:
        return self.effective_date > day

    def is_expired(self, day: date) -> bool:
        return self.expiry_date is not None and day > self.expiry_date

    def applies_to(self, product: str | None, region: str | None) -> bool:
        p_ok = self.product.lower() == "all" or product is None or self.product.lower() == product.lower()
        r_ok = self.region.upper() == "GLOBAL" or region is None or self.region.upper() == region.upper()
        return p_ok and r_ok

    @property
    def specificity(self) -> int:
        return (self.product.lower() != "all") + (self.region.upper() != "GLOBAL")

    def metadata(self) -> dict:
        return {k: (v.isoformat() if isinstance(v, date) else v) for k, v in {
            "doc_id": self.doc_id, "title": self.title, "version": self.version, "product": self.product,
            "region": self.region, "access_level": self.access_level, "effective_date": self.effective_date,
            "expiry_date": self.expiry_date, "doc_type": self.doc_type, "topic": self.topic}.items()}


@dataclass
class Chunk:
    chunk_id: str
    doc: Document
    section: str
    text: str


def normalise_for_hash(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def parse_document(raw: str, source: str = "", required: list[str] | None = None) -> Document:
    if not raw or not raw.strip():
        raise DocumentError("empty document")
    if "\x00" in raw:
        raise DocumentError("binary content")
    m = FRONT_MATTER.match(raw.lstrip("﻿"))
    if not m:
        raise DocumentError("missing YAML front matter")
    try:
        meta = yaml.safe_load(m.group(1)) or {}
    except yaml.YAMLError as exc:
        raise DocumentError(f"invalid front matter: {exc}") from exc
    if not isinstance(meta, dict):
        raise DocumentError("front matter is not a mapping")
    missing = [k for k in (required or REQUIRED) if meta.get(k) in (None, "")]
    if missing:
        raise DocumentError(f"missing metadata: {', '.join(missing)}")
    body = m.group(2).strip()
    if len(body) < 20:
        raise DocumentError("document body too short")
    try:
        version = int(meta["version"])
        eff = parse_iso(meta["effective_date"])
        exp = parse_iso(meta.get("expiry_date"))
    except (ValueError, TypeError) as exc:
        raise DocumentError(f"invalid version/date metadata: {exc}") from exc
    if exp and exp < eff:
        raise DocumentError("expiry_date is before effective_date")
    level = str(meta["access_level"]).lower()
    if level not in ACCESS_LEVELS:
        raise DocumentError(f"unknown access_level '{level}'")
    clean, removed = strip_injected_lines(body)
    return Document(
        doc_id=str(meta["doc_id"]).strip(), title=str(meta["title"]).strip(), version=version,
        product=str(meta["product"]).strip(), region=str(meta["region"]).strip().upper(),
        access_level=level, effective_date=eff, expiry_date=exp,
        doc_type=str(meta.get("doc_type", "policy")), topic=str(meta.get("topic") or meta["doc_id"]),
        text=clean, source=source, removed_injections=removed,
    )


def load_file(path: Path | str) -> Document:
    path = Path(path)
    return parse_document(path.read_text(encoding="utf-8"), source=path.name)


def load_directory(path: Path | str) -> list[Document]:
    docs = []
    for p in sorted(Path(path).glob("*")):
        if p.suffix.lower() in {".md", ".txt"}:
            docs.append(load_file(p))
    return docs


def chunk_document(doc: Document) -> list[Chunk]:
    chunks, section, buf = [], doc.title, []

    def flush():
        text = " ".join(" ".join(buf).split())
        if text:
            chunks.append(Chunk(f"{doc.key}#{len(chunks) + 1}", doc, section, text))

    for line in doc.text.splitlines():
        if line.startswith("#"):
            flush()
            buf = []
            section = line.lstrip("#").strip() or doc.title
        else:
            buf.append(line)
    flush()
    return chunks


# --------------------------------------------------------------------------- FAQ CSV
# The training project's knowledge base is dataset/dataset.csv (columns: prompt,response).
# Every row becomes one Document so the same metadata, versioning and access rules apply.
import csv as _csv
import io as _io

FAQ_DEFAULTS = {"product": "all", "region": "GLOBAL", "access_level": "public", "effective_date": "2025-01-01",
                "expiry_date": None, "version": 1}


def decode_text(raw: bytes) -> str:
    """The original dataset is Windows-1252 encoded; accept UTF-8 too."""
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    raise DocumentError("unreadable text encoding")


def faq_id(question: str) -> str:
    return "faq-" + hashlib.sha1(normalise_for_hash(question).encode()).hexdigest()[:8]


def _clean(text: str) -> str:
    text = text.replace("’", "'").replace("‘", "'").replace("“", '"').replace("”", '"')
    text = re.sub(r"\?{2,}", "", text)               # emoji lost in the CSV export show up as '??'
    return re.sub(r"[ \t]+", " ", text).strip()


def faq_rows(raw: bytes | str, source: str = "dataset.csv", defaults: dict | None = None
             ) -> tuple[list[Document], list[dict]]:
    """Parse an FAQ CSV. Returns (documents, invalid_rows)."""
    text = decode_text(raw) if isinstance(raw, bytes) else raw
    reader = _csv.DictReader(_io.StringIO(text))
    fields = {f.lower().strip(): f for f in (reader.fieldnames or [])}
    q_col = fields.get("prompt") or fields.get("question")
    a_col = fields.get("response") or fields.get("answer")
    if not q_col or not a_col:
        raise DocumentError("FAQ CSV needs 'prompt' and 'response' columns")
    base = {**FAQ_DEFAULTS, **(defaults or {})}
    docs, invalid = [], []
    for n, row in enumerate(reader, start=2):
        q, a = " ".join(_clean(row.get(q_col) or "").split()), _clean(row.get(a_col) or "")
        if len(q) < 3 or len(a) < 2:
            invalid.append({"row": n, "reason": "empty question or answer"})
            continue
        meta = {k: (row.get(fields[k]) or "").strip() or base[k] for k in base if k in fields} | \
               {k: base[k] for k in base if k not in fields}
        try:
            eff = parse_iso(meta["effective_date"])
            exp = parse_iso(meta.get("expiry_date"))
            version = int(meta["version"])
        except (ValueError, TypeError):
            invalid.append({"row": n, "reason": "invalid version/date metadata"})
            continue
        body, removed = strip_injected_lines(f"# {q}\n{a}")
        docs.append(Document(faq_id(q), q[:120].strip(), version, str(meta["product"]), str(meta["region"]).upper(),
                             str(meta["access_level"]).lower(), eff, exp, "faq", faq_id(q), body,
                             f"{source}#row{n}", removed))
    return docs, invalid


def load_faq_csv(path: Path | str, defaults: dict | None = None) -> list[Document]:
    path = Path(path)
    docs, _ = faq_rows(path.read_bytes(), path.name, defaults)
    return docs


def to_markdown(doc: Document) -> str:
    """Serialise any Document (including FAQ rows) to the front-matter format used in version snapshots."""
    meta = doc.metadata()
    meta["expiry_date"] = meta["expiry_date"] or ""
    head = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, width=1000).strip()
    return f"---\n{head}\n---\n{doc.text}\n"


def load_knowledge_base(kb_dir: Path | str, faq_csv: Path | str | None) -> list[Document]:
    docs = load_directory(kb_dir)
    if faq_csv and Path(faq_csv).exists():
        docs += load_faq_csv(faq_csv)
    return docs
