from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta, timezone
from threading import Lock

from .db import connect
from .services import add_log, now, run_pipeline


class TaskRunner:
    def __init__(self, workers: int = 2):
        self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="clipmatch")
        self._submitted: set[str] = set()
        self._resubmit: set[str] = set()
        self._lock = Lock()

    def submit(self, task_id: str) -> None:
        with self._lock:
            if task_id in self._submitted:
                self._resubmit.add(task_id)
                return
            self._submitted.add(task_id)
        future = self.executor.submit(run_pipeline, task_id)
        future.add_done_callback(lambda _: self._finished(task_id))

    def _finished(self, task_id: str) -> None:
        again = False
        with self._lock:
            self._submitted.discard(task_id)
            if task_id in self._resubmit:
                self._resubmit.discard(task_id)
                again = True
        if again:
            self.submit(task_id)

    def recover(self, stale_seconds: int = 60) -> int:
        cutoff = (datetime.now(timezone.utc) - timedelta(seconds=stale_seconds)).isoformat()
        recovered = []
        with connect() as db:
            rows = db.execute(
                "SELECT id,status FROM tasks WHERE status='PENDING' OR (status='PROCESSING' AND (heartbeat_at IS NULL OR heartbeat_at<?))",
                (cutoff,),
            ).fetchall()
            for row in rows:
                if row["status"] == "PROCESSING":
                    db.execute("UPDATE tasks SET status='PENDING',stage='recovered',progress=0,attempt=attempt+1,error_code='WORKER_LOST',error_message='检测到中断任务，已自动恢复',retryable=1,updated_at=? WHERE id=?", (now(), row["id"]))
                    add_log(db, row["id"], "recovered", "Worker 中断，任务已重新排队", "WARNING")
                recovered.append(row["id"])
        for task_id in recovered:
            self.submit(task_id)
        return len(recovered)

    def status(self) -> dict[str, int]:
        """Return a thread-safe, non-sensitive executor snapshot for diagnostics."""
        with self._lock:
            return {
                "active_tasks": len(self._submitted),
                "pending_resubmits": len(self._resubmit),
            }

    def shutdown(self) -> None:
        self.executor.shutdown(wait=True, cancel_futures=False)
