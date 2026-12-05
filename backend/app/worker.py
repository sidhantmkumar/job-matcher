"""Background worker process:  python -m app.worker

Polls the tasks table, claims one queued task at a time and runs it. Stops cleanly on
SIGTERM/SIGINT (docker compose stop / Ctrl+C) after the current task's next checkpoint.
"""
import logging
import signal
import time

from app.candidates.service import purge_raw_files
from app.db import SessionLocal, init_db
from app.logging_setup import setup_logging
from app.tasks.registry import load_handlers
from app.tasks.service import claim_next_task, recover_stale_tasks, run_task

log = logging.getLogger("worker")

POLL_SECONDS = 1.0
RECOVER_EVERY_SECONDS = 60.0
PURGE_EVERY_SECONDS = 3600.0


class Worker:
    def __init__(self):
        self.stopping = False
        self.last_purge = float("-inf")  # first purge runs right after start-up

    def stop(self, *_):
        log.info("Shutdown requested; finishing current task")
        self.stopping = True

    def run_once(self) -> bool:
        """Claim and run one task. Returns False if the queue was empty."""
        with SessionLocal() as db:
            task = claim_next_task(db)
        if task is None:
            return False
        log.info("Running task %s (%s)", task.id, task.type.value)
        status = run_task(task)
        log.info("Task %s finished: %s", task.id, status.value)
        return True

    def purge_if_due(self) -> None:
        """Retention: delete raw resume PDFs past RAW_PDF_RETENTION_DAYS (parsed data is kept)."""
        if time.monotonic() - self.last_purge < PURGE_EVERY_SECONDS:
            return
        self.last_purge = time.monotonic()
        try:
            with SessionLocal() as db:
                result = purge_raw_files(db)
            if result["version_files_deleted"] or result["orphan_files_deleted"]:
                log.info("Retention purge: %s", result)
        except Exception:  # noqa: BLE001 - housekeeping must never stop the worker
            log.exception("Retention purge failed; will retry next hour")

    def loop(self) -> None:
        last_recover = 0.0
        while not self.stopping:
            if time.monotonic() - last_recover > RECOVER_EVERY_SECONDS:
                with SessionLocal() as db:
                    n = recover_stale_tasks(db)
                if n:
                    log.warning("Recovered %d stale task(s)", n)
                last_recover = time.monotonic()
            self.purge_if_due()
            try:
                worked = self.run_once()
            except Exception:  # noqa: BLE001 - e.g. database briefly unavailable
                log.exception("Worker loop error; retrying shortly")
                worked = False
            if not worked:
                time.sleep(POLL_SECONDS)


def main() -> None:
    setup_logging()
    init_db()
    load_handlers()
    worker = Worker()
    signal.signal(signal.SIGTERM, worker.stop)
    signal.signal(signal.SIGINT, worker.stop)
    log.info("Worker started")
    worker.loop()
    log.info("Worker stopped")


if __name__ == "__main__":
    main()
