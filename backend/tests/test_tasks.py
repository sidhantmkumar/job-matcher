from datetime import timedelta

from app.db import SessionLocal
from app.models import Task, TaskLog, TaskStatus, TaskType, utcnow
from app.tasks.registry import task_handler
from app.tasks.service import claim_next_task, create_task, recover_stale_tasks, run_task

CRAWL = {"seed_url": "https://realpython.github.io/fake-jobs/", "max_depth": 1, "max_pages": 5}


def _new_task(params=None) -> Task:
    with SessionLocal() as db:
        return create_task(db, TaskType.crawl, params or {}, None)


def _claim() -> Task | None:
    with SessionLocal() as db:
        return claim_next_task(db)


def _reload(task_id: str) -> Task:
    with SessionLocal() as db:
        return db.get(Task, task_id)


def _logs(task_id: str) -> list[str]:
    with SessionLocal() as db:
        return [l.message for l in db.query(TaskLog).filter_by(task_id=task_id).order_by(TaskLog.id)]


# ------------------------------------------------------------------ API
def test_recruiter_creates_crawl_task(client, recruiter_headers):
    r = client.post("/tasks/crawl", json=CRAWL, headers=recruiter_headers)
    assert r.status_code == 201
    body = r.json()
    assert body["status"] == "queued"
    assert body["params"]["seed_url"] == "https://realpython.github.io/fake-jobs/"
    assert body["params"]["extractor"] == "fake_python_jobs"  # picked from the domain


def test_crawl_without_matching_extractor_is_rejected(client, recruiter_headers):
    r = client.post("/tasks/crawl", json={"seed_url": "https://example.com/jobs"}, headers=recruiter_headers)
    assert r.status_code == 422 and "No extractor" in r.json()["detail"]


def test_list_extractors(client, recruiter_headers):
    names = {e["name"] for e in client.get("/tasks/crawl/extractors", headers=recruiter_headers).json()}
    assert {"fake_python_jobs", "devboard"} <= names


def test_crawl_validation(client, recruiter_headers):
    assert client.post("/tasks/crawl", json={"seed_url": "not-a-url"}, headers=recruiter_headers).status_code == 422
    bad_depth = {**CRAWL, "max_depth": 99}
    assert client.post("/tasks/crawl", json=bad_depth, headers=recruiter_headers).status_code == 422


def test_candidate_cannot_crawl_or_see_staff_tasks(client, recruiter_headers, candidate_headers):
    assert client.post("/tasks/crawl", json=CRAWL, headers=candidate_headers).status_code == 403
    task_id = client.post("/tasks/crawl", json=CRAWL, headers=recruiter_headers).json()["id"]
    assert client.get(f"/tasks/{task_id}", headers=candidate_headers).status_code == 404
    assert client.get("/tasks", headers=candidate_headers).json()["total"] == 0


def test_cancel_queued_task(client, recruiter_headers):
    task_id = client.post("/tasks/crawl", json=CRAWL, headers=recruiter_headers).json()["id"]
    r = client.post(f"/tasks/{task_id}/cancel", headers=recruiter_headers)
    assert r.json()["status"] == "cancelled"
    # Cancelling a finished task is a conflict, and the worker never picks it up.
    assert client.post(f"/tasks/{task_id}/cancel", headers=recruiter_headers).status_code == 409
    assert _claim() is None


def test_list_filter_and_incremental_logs(client, recruiter_headers):
    task_id = client.post("/tasks/crawl", json=CRAWL, headers=recruiter_headers).json()["id"]
    page = client.get("/tasks?status=queued&type=crawl", headers=recruiter_headers).json()
    assert page["total"] == 1

    first = client.get(f"/tasks/{task_id}/logs", headers=recruiter_headers).json()
    assert len(first) == 1
    client.post(f"/tasks/{task_id}/cancel", headers=recruiter_headers)
    newer = client.get(f"/tasks/{task_id}/logs?after_id={first[-1]['id']}", headers=recruiter_headers).json()
    assert [l["message"] for l in newer] == ["Cancelled before it started"]


# ------------------------------------------------------------------ worker
def test_successful_run_records_progress_and_result(client):
    @task_handler(TaskType.crawl)
    def fake(ctx):
        ctx.set_total(3)
        for i in range(3):
            ctx.check_cancelled()
            ctx.log(f"page {i}")
            ctx.set_progress(i + 1)
        return {"pages": 3}

    task = _new_task()
    claimed = _claim()
    assert claimed.id == task.id and claimed.status == TaskStatus.running
    assert run_task(claimed) == TaskStatus.completed

    done = _reload(task.id)
    assert done.status == TaskStatus.completed
    assert (done.progress_done, done.progress_total) == (3, 3)
    assert done.result == {"pages": 3}
    assert done.started_at and done.finished_at


def test_handler_exception_fails_task_without_leaking_pii(client):
    @task_handler(TaskType.crawl)
    def broken(ctx):
        raise RuntimeError("could not parse resume of john.smith@gmail.com")

    task = _new_task()
    assert run_task(_claim()) == TaskStatus.failed
    failed = _reload(task.id)
    assert failed.status == TaskStatus.failed
    assert "john.smith@gmail.com" not in failed.error
    assert all("john.smith@gmail.com" not in m for m in _logs(task.id))


def test_cancel_while_running(client):
    @task_handler(TaskType.crawl)
    def slow(ctx):
        with SessionLocal() as db:  # simulate the user clicking Cancel mid-run
            db.get(Task, ctx.task_id).cancel_requested = True
            db.commit()
        ctx.check_cancelled()
        raise AssertionError("should have stopped")

    task = _new_task()
    assert run_task(_claim()) == TaskStatus.cancelled
    assert _reload(task.id).status == TaskStatus.cancelled


def test_unknown_task_type_fails_cleanly(client):
    from app.tasks import registry

    registry._HANDLERS.pop(TaskType.crawl, None)  # simulate a type with no handler
    task = _new_task()
    assert run_task(_claim()) == TaskStatus.failed
    assert "Unsupported task type" in _reload(task.id).error


def test_each_task_claimed_only_once(client):
    _new_task()
    assert _claim() is not None
    assert _claim() is None


def test_stale_running_task_is_requeued_then_given_up(client):
    task = _new_task()
    _claim()
    with SessionLocal() as db:
        t = db.get(Task, task.id)
        t.heartbeat_at = utcnow() - timedelta(minutes=30)
        db.commit()
        assert recover_stale_tasks(db) == 1
    assert _reload(task.id).status == TaskStatus.queued

    with SessionLocal() as db:
        t = db.get(Task, task.id)
        t.status, t.attempts, t.heartbeat_at = TaskStatus.running, 3, utcnow() - timedelta(minutes=30)
        db.commit()
        recover_stale_tasks(db)
    assert _reload(task.id).status == TaskStatus.failed


def test_checkpoint_survives_restart(client):
    @task_handler(TaskType.crawl)
    def resumable(ctx):
        seen = ctx.checkpoint.get("done", 0)
        ctx.save_checkpoint({"done": seen + 1})
        return {"started_from": seen}

    task = _new_task()
    claimed = _claim()
    with SessionLocal() as db:  # pretend a previous attempt saved progress
        db.get(Task, task.id).checkpoint = {"done": 7}
        db.commit()
    claimed = _reload(task.id)
    run_task(claimed)
    assert _reload(task.id).result == {"started_from": 7}
