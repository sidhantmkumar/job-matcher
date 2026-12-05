"""Task lifecycle: create, claim, run, cancel, recover.

State machine:   queued -> running -> completed | failed | cancelled
                 queued -> cancelled            (cancelled before a worker picked it up)
                 running -> queued              (worker died; recovered and resumed from checkpoint)
"""
import logging
import traceback
from datetime import timedelta

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.crypto import redact_pii
from app.db import SessionLocal
from app.models import Task, TaskLog, TaskStatus, TaskType, utcnow
from app.tasks.context import TaskCancelled, TaskContext
from app.tasks.registry import get_handler

log = logging.getLogger(__name__)

FINISHED = (TaskStatus.completed, TaskStatus.failed, TaskStatus.cancelled)
STALE_AFTER = timedelta(minutes=5)
MAX_ATTEMPTS = 3


def create_task(db: Session, task_type: TaskType, params: dict, user_id: str | None) -> Task:
    task = Task(type=task_type, params=params, created_by=user_id, status=TaskStatus.queued)
    db.add(task)
    db.flush()
    db.add(TaskLog(task_id=task.id, message=f"Task created ({task_type.value})"))
    db.commit()
    db.refresh(task)
    return task


def request_cancel(db: Session, task: Task) -> Task:
    """Queued -> cancelled immediately. Running -> flag; the handler stops at its next check."""
    if task.status in FINISHED:
        raise ValueError(f"Task is already {task.status.value}")
    # Atomic: only succeeds if the worker hasn't claimed it in the meantime.
    res = db.execute(
        update(Task)
        .where(Task.id == task.id, Task.status == TaskStatus.queued)
        .values(status=TaskStatus.cancelled, cancel_requested=True, finished_at=utcnow())
    )
    if res.rowcount == 1:
        db.add(TaskLog(task_id=task.id, level="WARN", message="Cancelled before it started"))
    else:
        db.execute(update(Task).where(Task.id == task.id).values(cancel_requested=True))
        db.add(TaskLog(task_id=task.id, level="WARN", message="Cancel requested; stopping after the current step"))
    db.commit()
    db.refresh(task)
    return task


def claim_next_task(db: Session) -> Task | None:
    """Atomically move the oldest queued task to running.

    The UPDATE ... WHERE status='queued' only succeeds for one worker, so several workers
    can run side by side without picking the same task (works on Postgres and SQLite).
    """
    ids = db.scalars(
        select(Task.id).where(Task.status == TaskStatus.queued).order_by(Task.created_at).limit(5)
    ).all()
    for task_id in ids:
        now = utcnow()
        res = db.execute(
            update(Task)
            .where(Task.id == task_id, Task.status == TaskStatus.queued)
            .values(status=TaskStatus.running, started_at=now, heartbeat_at=now, attempts=Task.attempts + 1)
        )
        db.commit()
        if res.rowcount == 1:
            return db.get(Task, task_id)
    return None


def _finish(task_id: str, status: TaskStatus, result: dict | None = None, error: str | None = None) -> None:
    with SessionLocal() as db:
        values = {"status": status, "finished_at": utcnow(), "heartbeat_at": utcnow()}
        if result is not None:
            values["result"] = result
        if error is not None:
            values["error"] = error
        db.execute(update(Task).where(Task.id == task_id).values(**values))
        db.commit()


def run_task(task: Task) -> TaskStatus:
    """Run one claimed task to the end. Never raises: every outcome becomes a task status."""
    ctx = TaskContext(task.id, task.params or {}, task.checkpoint or {})
    handler = get_handler(task.type)
    if handler is None:
        ctx.error(f"No handler registered for task type '{task.type.value}'")
        _finish(task.id, TaskStatus.failed, error=f"Unsupported task type: {task.type.value}")
        return TaskStatus.failed

    if task.attempts > 1:
        ctx.warn(f"Resuming (attempt {task.attempts}) from saved checkpoint")
    ctx.log("Started")
    try:
        ctx.check_cancelled()
        result = handler(ctx) or {}
    except TaskCancelled:
        ctx.warn("Cancelled by user")
        _finish(task.id, TaskStatus.cancelled)
        return TaskStatus.cancelled
    except Exception as exc:  # noqa: BLE001 - a task failure must never kill the worker
        message = redact_pii(f"{type(exc).__name__}: {exc}")
        ctx.error(f"Failed: {message}")
        ctx.log(redact_pii(traceback.format_exc(limit=5)), "DEBUG")
        log.exception("Task %s failed", task.id)
        _finish(task.id, TaskStatus.failed, error=message)
        return TaskStatus.failed

    ctx.log(f"Completed: {result}")
    _finish(task.id, TaskStatus.completed, result=result)
    return TaskStatus.completed


def recover_stale_tasks(db: Session, stale_after: timedelta = STALE_AFTER) -> int:
    """Running tasks whose heartbeat stopped (worker crashed / container restarted).

    Re-queue them so they resume from their checkpoint; give up after MAX_ATTEMPTS.
    """
    cutoff = utcnow() - stale_after
    stale = db.scalars(
        select(Task).where(Task.status == TaskStatus.running, Task.heartbeat_at < cutoff)
    ).all()
    for task in stale:
        if task.attempts >= MAX_ATTEMPTS:
            task.status = TaskStatus.failed
            task.error = f"Worker stopped responding {task.attempts} times; giving up"
            task.finished_at = utcnow()
            db.add(TaskLog(task_id=task.id, level="ERROR", message=task.error))
        elif task.cancel_requested:
            task.status = TaskStatus.cancelled
            task.finished_at = utcnow()
        else:
            task.status = TaskStatus.queued
            db.add(TaskLog(task_id=task.id, level="WARN", message="Worker lost; task re-queued to resume"))
    db.commit()
    return len(stale)
