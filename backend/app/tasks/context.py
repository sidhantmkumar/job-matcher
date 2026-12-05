"""TaskContext: the only way a task handler talks to the outside world.

Every call opens its own short DB session and commits immediately, so the API (and the UI
polling it) sees progress and logs live, while the handler's own work stays independent.
"""
from sqlalchemy import update

from app.crypto import redact_pii
from app.db import SessionLocal
from app.models import Task, TaskLog, utcnow


class TaskCancelled(Exception):
    """Raised inside a handler when the user asked to cancel; the worker marks the task cancelled."""


class TaskContext:
    def __init__(self, task_id: str, params: dict, checkpoint: dict | None = None):
        self.task_id = task_id
        self.params = params
        self.checkpoint = checkpoint or {}

    # ---- logging
    def log(self, message: str, level: str = "INFO") -> None:
        with SessionLocal() as db:
            db.add(TaskLog(task_id=self.task_id, level=level, message=redact_pii(message)[:4000]))
            db.execute(update(Task).where(Task.id == self.task_id).values(heartbeat_at=utcnow()))
            db.commit()

    def warn(self, message: str) -> None:
        self.log(message, "WARN")

    def error(self, message: str) -> None:
        self.log(message, "ERROR")

    # ---- progress
    def set_total(self, total: int | None) -> None:
        self._update(progress_total=total)

    def set_progress(self, done: int, total: int | None = None) -> None:
        values = {"progress_done": done}
        if total is not None:
            values["progress_total"] = total
        self._update(**values)

    def save_checkpoint(self, checkpoint: dict) -> None:
        """Persist resumable state (e.g. crawl frontier) so a restarted task can continue."""
        self.checkpoint = checkpoint
        self._update(checkpoint=checkpoint)

    # ---- cancellation
    def is_cancel_requested(self) -> bool:
        with SessionLocal() as db:
            task = db.get(Task, self.task_id)
            return bool(task and task.cancel_requested)

    def check_cancelled(self) -> None:
        """Call between units of work (each page, each file). Raises TaskCancelled if requested."""
        if self.is_cancel_requested():
            raise TaskCancelled()

    def _update(self, **values) -> None:
        with SessionLocal() as db:
            db.execute(update(Task).where(Task.id == self.task_id).values(heartbeat_at=utcnow(), **values))
            db.commit()
