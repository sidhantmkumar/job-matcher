"""Candidate self-service: my profile, my best jobs, my resume history, delete me.

Uploading a new version is the normal POST /resumes/upload (one file). These endpoints are
shortcuts that use the logged-in candidate's own profile, so the UI never needs their id.
"""
from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.audit import audit
from app.candidates.service import activate_version, candidate_out, delete_candidate, list_versions, own_candidate
from app.db import get_db
from app.deps import require_roles
from app.matching.views import jobs_for_candidate, weights_query
from app.models import Role, User
from app.schemas import CandidateOut, JobMatchList, ResumeVersionOut, ScoringWeights

router = APIRouter(prefix="/me", tags=["me (candidate self-service)"])
candidate_only = require_roles(Role.candidate)


@router.get("/profile", response_model=CandidateOut)
def my_profile(db: Session = Depends(get_db), user: User = Depends(candidate_only)):
    return candidate_out(own_candidate(db, user), reveal_contact=True)


@router.get("/matches", response_model=JobMatchList)
def my_matches(
    limit: int = Query(default=10, ge=1, le=100),
    weights: ScoringWeights | None = Depends(weights_query),
    db: Session = Depends(get_db),
    user: User = Depends(candidate_only),
):
    return jobs_for_candidate(db, own_candidate(db, user), weights, limit)


@router.get("/versions", response_model=list[ResumeVersionOut])
def my_versions(db: Session = Depends(get_db), user: User = Depends(candidate_only)):
    return list_versions(own_candidate(db, user))


@router.post("/versions/{version_id}/activate", response_model=dict)
def activate_my_version(version_id: str, db: Session = Depends(get_db), user: User = Depends(candidate_only)):
    cand = own_candidate(db, user)
    task_id = activate_version(db, cand, version_id, user)
    return {"candidate_id": cand.id, "current_version_id": cand.current_version_id, "match_task_id": task_id}


@router.delete("", response_model=dict)
def delete_me(db: Session = Depends(get_db), user: User = Depends(candidate_only)):
    """Delete my profile, resumes and matches, AND my login. Can't be undone."""
    result = {"candidate_id": None}
    if user.candidate_id:
        result = delete_candidate(db, own_candidate(db, user), user)
    user_id = user.id
    db.delete(user)
    db.commit()
    audit(db, None, "delete_account", user_id)
    return {**result, "account_deleted": True}
