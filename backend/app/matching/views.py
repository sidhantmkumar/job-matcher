"""Building the "best jobs for a candidate" / "best candidates for a job" responses.

Default weights -> the stored scores (fast, and they have previous_score for "62 -> 81").
Custom weights  -> scored on the fly with the same score_match() function, nothing saved.
"""
from fastapi import HTTPException, Query, status
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.matching.engine import (
    rank_candidates_on_the_fly,
    rank_jobs_on_the_fly,
    top_candidates_for_job,
    top_jobs_for_candidate,
)
from app.models import Candidate, Job
from app.schemas import (
    CandidateMatch,
    CandidateMatchList,
    CandidateSummary,
    JobMatch,
    JobMatchList,
    JobSummary,
    ScoringWeights,
)


def weights_query(
    w_required: float | None = Query(default=None, ge=0, description="Custom weight (default 70)"),
    w_nice: float | None = Query(default=None, ge=0, description="Custom weight (default 15)"),
    w_experience: float | None = Query(default=None, ge=0, description="Custom weight (default 10)"),
    w_location: float | None = Query(default=None, ge=0, description="Custom weight (default 5)"),
) -> ScoringWeights | None:
    """FastAPI dependency: None when no weight is given (= use the stored scores).
    A weight left out keeps its default, so ?w_location=0 changes just that one."""
    given = {"required": w_required, "nice_to_have": w_nice, "experience": w_experience, "location": w_location}
    if all(v is None for v in given.values()):
        return None
    try:
        return ScoringWeights(**{k: v for k, v in given.items() if v is not None})
    except ValidationError:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "At least one weight must be positive")


def _match_fields(r) -> dict:
    return {"score": r.score, "matched_skills": r.matched_skills, "missing_skills": r.missing_skills,
            "breakdown": r.breakdown, "explanation": r.explanation}


def jobs_for_candidate(db: Session, candidate: Candidate, weights: ScoringWeights | None, limit: int) -> JobMatchList:
    items = []
    if weights is None:
        matches = top_jobs_for_candidate(db, candidate.id, limit)
        jobs = {j.id: j for j in db.scalars(select(Job).where(Job.id.in_([m.job_id for m in matches])))}
        for rank, m in enumerate(matches, start=1):
            items.append(JobMatch(rank=rank, job=JobSummary.model_validate(jobs[m.job_id]),
                                  candidate_id=m.candidate_id, job_id=m.job_id, previous_score=m.previous_score,
                                  **_match_fields(m)))
    else:
        for rank, (job, r) in enumerate(rank_jobs_on_the_fly(db, candidate, weights, limit), start=1):
            items.append(JobMatch(rank=rank, job=JobSummary.model_validate(job),
                                  candidate_id=candidate.id, job_id=job.id, **_match_fields(r)))
    return JobMatchList(custom_weights=weights is not None, weights=weights or ScoringWeights(), items=items)


def candidates_for_job(db: Session, job: Job, weights: ScoringWeights | None, limit: int) -> CandidateMatchList:
    items = []
    if weights is None:
        matches = top_candidates_for_job(db, job.id, limit)
        cands = {c.id: c for c in db.scalars(select(Candidate).where(Candidate.id.in_([m.candidate_id for m in matches])))}
        for rank, m in enumerate(matches, start=1):
            items.append(CandidateMatch(rank=rank, candidate=CandidateSummary.model_validate(cands[m.candidate_id]),
                                        candidate_id=m.candidate_id, job_id=m.job_id,
                                        previous_score=m.previous_score, **_match_fields(m)))
    else:
        for rank, (cand, r) in enumerate(rank_candidates_on_the_fly(db, job, weights, limit), start=1):
            items.append(CandidateMatch(rank=rank, candidate=CandidateSummary.model_validate(cand),
                                        candidate_id=cand.id, job_id=job.id, **_match_fields(r)))
    return CandidateMatchList(custom_weights=weights is not None, weights=weights or ScoringWeights(), items=items)
