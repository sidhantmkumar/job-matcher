"""Background task API: create crawls and re-matches, list, inspect, read logs, cancel.

Live progress: the UI polls GET /tasks/{id} and GET /tasks/{id}/logs?after_id=<last seen>,
which returns only new log lines, so polling every second or two stays cheap.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, staff_only
from app.extractors.registry import all_extractors, get_extractor
from app.models import Role, Task, TaskLog, TaskStatus, TaskType, User
from app.matching.engine import enqueue_match
from app.schemas import CrawlParams, MatchParams, TaskLogOut, TaskOut, TaskPage
from app.tasks.service import create_task, request_cancel

router = APIRouter(prefix="/tasks", tags=["tasks"])


def _get_visible_task(db: Session, task_id: str, user: User) -> Task:
    task = db.get(Task, task_id)
    # Candidates only see their own tasks (e.g. their resume uploads). 404, not 403,
    # so a candidate can't probe which task ids exist.
    if task is None or (user.role == Role.candidate and task.created_by != user.id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Task not found")
    return task


@router.post("/crawl", response_model=TaskOut, status_code=201)
def create_crawl_task(params: CrawlParams, db: Session = Depends(get_db), user: User = Depends(staff_only)):
    try:  # fail fast in the API instead of queuing a task that can only fail
        extractor = get_extractor(params.extractor, params.seed_url)
    except ValueError as exc:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, str(exc))
    return create_task(db, TaskType.crawl, {**params.model_dump(), "extractor": extractor.name}, user.id)


@router.post("/match", response_model=TaskOut, status_code=201)
def create_match_task(params: MatchParams | None = None, db: Session = Depends(get_db),
                      user: User = Depends(staff_only)):
    """Re-score on demand. Empty body = every candidate against every job.

    Crawls and resume uploads queue this automatically for the jobs / candidates they changed.
    """
    params = params or MatchParams()
    return enqueue_match(db, candidate_ids=params.candidate_ids, job_ids=params.job_ids,
                         created_by=user.id, reason=params.reason or "requested by user")


@router.get("/crawl/extractors", response_model=list[dict])
def list_extractors(_: User = Depends(staff_only)):
    """Sites the crawler knows how to read (one plug-in file each)."""
    return [
        {"name": e.name, "domains": list(e.domains), "needs_browser": e.needs_browser}
        for e in all_extractors().values()
    ]


@router.get("", response_model=TaskPage)
def list_tasks(
    status_: TaskStatus | None = Query(default=None, alias="status"),
    type_: TaskType | None = Query(default=None, alias="type"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    query = select(Task)
    if status_:
        query = query.where(Task.status == status_)
    if type_:
        query = query.where(Task.type == type_)
    if user.role == Role.candidate:
        query = query.where(Task.created_by == user.id)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(query.order_by(Task.created_at.desc()).limit(limit).offset(offset)).all()
    return {"total": total, "items": [TaskOut.model_validate(t) for t in items]}


@router.get("/{task_id}", response_model=TaskOut)
def get_task(task_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return _get_visible_task(db, task_id, user)


@router.get("/{task_id}/logs", response_model=list[TaskLogOut])
def get_task_logs(
    task_id: str,
    after_id: int = Query(default=0, ge=0, description="Only return log lines newer than this id"),
    limit: int = Query(default=500, ge=1, le=2000),
    level: str | None = Query(default=None, description="INFO / WARN / ERROR / DEBUG"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    _get_visible_task(db, task_id, user)
    query = select(TaskLog).where(TaskLog.task_id == task_id, TaskLog.id > after_id)
    if level:
        query = query.where(TaskLog.level == level.upper())
    return db.scalars(query.order_by(TaskLog.id).limit(limit)).all()


@router.post("/{task_id}/cancel", response_model=TaskOut)
def cancel_task(task_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    task = _get_visible_task(db, task_id, user)
    try:
        return request_cancel(db, task)
    except ValueError as exc:
        raise HTTPException(status.HTTP_409_CONFLICT, str(exc))
