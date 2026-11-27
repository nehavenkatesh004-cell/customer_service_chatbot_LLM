"""Upload storage with automatic deletion after the configured retention period."""
from __future__ import annotations

import hashlib
import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from pathlib import Path

from ..clock import Clock, SystemClock
from ..config import Settings, get_settings


class FileExpired(FileNotFoundError):
    """The upload passed its retention period and was deleted."""


@dataclass
class StoredFile:
    file_id: str
    customer_id: str
    filename: str
    uploaded_at: datetime
    path: Path
    sha256: str


class UploadStore:
    def __init__(self, settings: Settings | None = None, clock: Clock | None = None, root: Path | str | None = None):
        self.settings = settings or get_settings()
        self.clock = clock or SystemClock()
        self.root = Path(root) if root else self.settings.path("multimodal.upload_dir")
        self.root.mkdir(parents=True, exist_ok=True)
        self.deleted: list[str] = []

    @property
    def retention(self) -> timedelta:
        return timedelta(hours=float(self.settings.get("multimodal.retention_hours", 24)))

    def save(self, data: bytes, filename: str, customer_id: str) -> StoredFile:
        fid = uuid.uuid4().hex[:16]
        path = self.root / f"{fid}.bin"                  # never trust the uploaded name on disk
        path.write_bytes(data)
        meta = {"file_id": fid, "customer_id": customer_id, "filename": Path(filename).name[:100],
                "uploaded_at": self.clock.now().isoformat(), "sha256": hashlib.sha256(data).hexdigest()}
        (self.root / f"{fid}.json").write_text(json.dumps(meta))
        return StoredFile(fid, customer_id, meta["filename"], self.clock.now(), path, meta["sha256"])

    def _meta(self, fid: str) -> dict | None:
        p = self.root / f"{fid}.json"
        return json.loads(p.read_text()) if p.exists() else None

    def get(self, file_id: str, customer_id: str | None = None) -> StoredFile:
        meta = self._meta(file_id)
        if meta is None:
            raise FileExpired(f"file {file_id} no longer available")
        uploaded = datetime.fromisoformat(meta["uploaded_at"])
        if self.clock.now() - uploaded >= self.retention:
            self._delete(file_id)
            raise FileExpired(f"file {file_id} expired after {self.retention}")
        if customer_id and meta["customer_id"] != customer_id:
            raise PermissionError("file belongs to another customer")
        return StoredFile(file_id, meta["customer_id"], meta["filename"], uploaded, self.root / f"{file_id}.bin",
                          meta["sha256"])

    def purge_expired(self) -> list[str]:
        """Run on a schedule: deletes every upload older than the retention period."""
        now = self.clock.now()
        removed = []
        for mp in self.root.glob("*.json"):
            meta = json.loads(mp.read_text())
            if now - datetime.fromisoformat(meta["uploaded_at"]) >= self.retention:
                self._delete(meta["file_id"])
                removed.append(meta["file_id"])
        return removed

    def _delete(self, fid: str) -> None:
        for suffix in (".bin", ".json"):
            p = self.root / f"{fid}{suffix}"
            if p.exists():
                p.unlink()
        self.deleted.append(fid)

    def count(self) -> int:
        return len(list(self.root.glob("*.bin")))
