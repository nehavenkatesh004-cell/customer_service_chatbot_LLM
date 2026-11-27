"""Background processing: anything that takes longer than the configured limit
(30 s) is moved to a background queue and the customer is notified when it is
done, instead of the chat hanging."""
from __future__ import annotations

import itertools
import threading
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeout
from datetime import datetime

from ..security.masking import mask_text
from .analyzer import AnalysisResult, FileAnalyzer
from .safety import UnsafeFile
from .storage import FileExpired

_ids = itertools.count(1)


class ProcessingService:
    def __init__(self, analyzer: FileAnalyzer, workers: int = 4):
        self.analyzer = analyzer
        self.pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="file-worker")
        self.jobs: dict[str, dict] = {}
        self.notifications: list[dict] = []       # outbox shown to the customer (chat/email/push)
        self._lock = threading.Lock()

    @property
    def timeout(self) -> float:
        return float(self.analyzer.settings.get("multimodal.processing_timeout_seconds", 30))

    def submit(self, data: bytes, filename: str, customer_id: str, message: str = "") -> AnalysisResult:
        # safety + storage are fast and must happen before anything is queued
        try:
            stored, kind = self.analyzer.intake(data, filename, customer_id)
        except UnsafeFile as exc:
            return AnalysisResult("rejected", f"I can't accept this file: {exc}.", issues=[str(exc)])
        future = self.pool.submit(self.analyzer.analyze_stored, stored.file_id, kind, customer_id, message)
        try:
            return future.result(timeout=self.timeout)
        except FutureTimeout:
            job_id = f"JOB-{next(_ids):05d}"
            with self._lock:
                self.jobs[job_id] = {"status": "queued", "customer_id": customer_id, "file_id": stored.file_id,
                                     "queued_at": datetime.now().isoformat(timespec="seconds"), "result": None}
            future.add_done_callback(lambda f, j=job_id: self._finish(j, f))
            return AnalysisResult("queued", f"Your file is taking longer than usual to process. I've moved it to a "
                                  f"background queue (reference {job_id}) and will notify you here as soon as it's "
                                  "done - you can keep chatting meanwhile.", stored.file_id, kind, job_id=job_id)
        except FileExpired as exc:
            return AnalysisResult("expired", f"That file is no longer available ({exc}). Please upload it again.")

    def _finish(self, job_id: str, future) -> None:
        try:
            result: AnalysisResult = future.result()
            status, reply = "done", result.reply
        except FileExpired:
            result, status, reply = None, "expired", "Your file expired before processing finished; please upload it again."
        except Exception as exc:     # never leak stack traces to customers
            result, status, reply = None, "failed", f"Processing failed ({exc.__class__.__name__}); please try again."
        with self._lock:
            job = self.jobs[job_id]
            job.update(status=status, result=result.as_dict() if result else None)
            self.notifications.append({"customer_id": job["customer_id"], "job_id": job_id,
                                       "message": f"Update on {job_id}: " + mask_text(reply)})

    def wait_all(self, timeout: float = 60) -> None:
        self.pool.shutdown(wait=True, cancel_futures=False)
        self.pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="file-worker")
