"""Job postings: search, detail, and the best candidates for a job.

Every logged-in user may browse jobs (candidates need them too). Only staff see which
candidates fit a job, because that list shows other people's profiles.
"""
from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user, staff_only
from app.matching.views import candidates_for_job, weights_query
from app.models import Job, User
from app.queries import job_query
from app.schemas import CandidateMatchList, JobOut, JobPage, JobSummary, ScoringWeights

router = APIRouter(prefix="/jobs", tags=["jobs"])


def get_job_or_404(db: Session, job_id: str) -> Job:
    job = db.get(Job, job_id)
    if job is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Job not found")
    return job


@router.get("", response_model=JobPage)
def search_jobs(
    q: str | None = Query(default=None, max_length=200, description="Text in title, company or description"),
    skill: list[str] = Query(default=[], description="Repeat for several; all must match (synonyms OK: 'reactjs')"),
    city: str | None = Query(default=None, max_length=100),
    remote: bool | None = None,
    source: str | None = Query(default=None, description="e.g. devboard, fake_python_jobs"),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(get_current_user),
):
    query = job_query(q, skill, city, remote, source)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(query.order_by(Job.posted_date.desc().nulls_last(), Job.id).limit(limit).offset(offset)).all()
    return {"total": total, "items": [JobSummary.model_validate(j) for j in items]}


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: str, db: Session = Depends(get_db), _: User = Depends(get_current_user)):
    return get_job_or_404(db, job_id)


@router.get("/{job_id}/matches", response_model=CandidateMatchList)
def job_matches(
    job_id: str,
    limit: int = Query(default=10, ge=1, le=100),
    weights: ScoringWeights | None = Depends(weights_query),
    db: Session = Depends(get_db),
    _: User = Depends(staff_only),
):
    """Best-fit candidates for this job, best first. Add w_* parameters to try other weights."""
    return candidates_for_job(db, get_job_or_404(db, job_id), weights, limit)
