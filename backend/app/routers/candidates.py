"""Candidates: search (staff), detail, best jobs, resume versions + rollback, delete.

A candidate user may open their own id here too; the /me endpoints are shortcuts for them.
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.candidates.service import (
    activate_version,
    delete_candidate,
    get_visible_candidate,
    list_versions,
    view_candidate,
)
from app.db import get_db
from app.deps import admin_only, get_current_user, staff_only
from app.matching.views import jobs_for_candidate, weights_query
from app.models import Candidate, User
from app.queries import candidate_query
from app.schemas import CandidateOut, CandidatePage, CandidateSummary, JobMatchList, ResumeVersionOut, ScoringWeights

router = APIRouter(prefix="/candidates", tags=["candidates"])


@router.get("", response_model=CandidatePage)
def search_candidates(
    q: str | None = Query(default=None, max_length=200, description="Text in name, title or summary"),
    skill: list[str] = Query(default=[], description="Repeat for several; all must match"),
    city: str | None = Query(default=None, max_length=100),
    min_years: float | None = Query(default=None, ge=0, le=60),
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    db: Session = Depends(get_db),
    _: User = Depends(staff_only),
):
    """Lists never include contact details; open one candidate to see them (audit-logged)."""
    query = candidate_query(q, skill, city, min_years)
    total = db.scalar(select(func.count()).select_from(query.subquery()))
    items = db.scalars(query.order_by(Candidate.updated_at.desc(), Candidate.id).limit(limit).offset(offset)).all()
    return {"total": total, "items": [CandidateSummary.model_validate(c) for c in items]}


@router.get("/{candidate_id}", response_model=CandidateOut)
def get_candidate(candidate_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return view_candidate(db, get_visible_candidate(db, candidate_id, user), user)


@router.get("/{candidate_id}/matches", response_model=JobMatchList)
def candidate_matches(
    candidate_id: str,
    limit: int = Query(default=10, ge=1, le=100),
    weights: ScoringWeights | None = Depends(weights_query),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Best-fit jobs, best first, with matched/missing skills and previous_score after a resume update."""
    return jobs_for_candidate(db, get_visible_candidate(db, candidate_id, user), weights, limit)


@router.get("/{candidate_id}/versions", response_model=list[ResumeVersionOut])
def candidate_versions(candidate_id: str, db: Session = Depends(get_db), user: User = Depends(get_current_user)):
    return list_versions(get_visible_candidate(db, candidate_id, user))


@router.post("/{candidate_id}/versions/{version_id}/activate", response_model=dict)
def activate_candidate_version(candidate_id: str, version_id: str, db: Session = Depends(get_db),
                               user: User = Depends(get_current_user)):
    """Roll back to an older resume version (re-scoring is queued as a match task)."""
    cand = get_visible_candidate(db, candidate_id, user)
    task_id = activate_version(db, cand, version_id, user)
    return {"candidate_id": cand.id, "current_version_id": cand.current_version_id, "match_task_id": task_id}


@router.delete("/{candidate_id}", response_model=dict)
def remove_candidate(candidate_id: str, db: Session = Depends(get_db), user: User = Depends(admin_only)):
    """Right to be forgotten: profile, every resume version and PDF, and all matches. Admin only
    (candidates delete themselves with DELETE /me)."""
    return delete_candidate(db, get_visible_candidate(db, candidate_id, user), user)
