"""Storing scores: (re)score candidate x job pairs into the `matches` table, and read top-10 lists.

Every pair is stored (the brief: score every candidate against every job), one row per pair,
so "top 10 jobs for a candidate" and "top 10 candidates for a job" are plain ORDER BY queries.

previous_score: when a re-score CHANGES a pair's score, the old score is kept in
`previous_score`, which powers "Backend Developer: 62 -> 81" after a resume update. When the
score doesn't change, `previous_score` is left alone, so a later unrelated re-score (e.g. a
crawl) doesn't wipe out the last real change.
"""
from collections.abc import Callable

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.matching.scoring import MatchResult, score_match
from app.models import Candidate, Job, Match, Task, TaskType, utcnow
from app.schemas import ScoringWeights
from app.tasks.service import create_task


def rescore(
    db: Session,
    candidate_ids: list[str] | None = None,
    job_ids: list[str] | None = None,
    on_progress: Callable[[int, int], None] = lambda done, total: None,
    check_cancelled: Callable[[], None] = lambda: None,
) -> dict:
    """Score the given candidates against the given jobs (None = all). Commits once per candidate.

    * new resume version  -> candidate_ids=[that candidate], job_ids=None
    * crawl saved jobs    -> candidate_ids=None, job_ids=[created or updated jobs]
    * "recompute all"     -> both None
    """
    cand_q = select(Candidate)
    job_q = select(Job)
    if candidate_ids is not None:
        cand_q = cand_q.where(Candidate.id.in_(candidate_ids))
    if job_ids is not None:
        job_q = job_q.where(Job.id.in_(job_ids))
    candidates = db.scalars(cand_q.order_by(Candidate.id)).all()
    jobs = db.scalars(job_q.order_by(Job.id)).all()

    counts = {"candidates": len(candidates), "jobs": len(jobs), "pairs": 0,
              "created": 0, "changed": 0, "unchanged": 0}
    changes = []
    on_progress(0, len(candidates))
    for i, cand in enumerate(candidates, start=1):
        check_cancelled()  # between candidates: never leaves one half-scored
        existing_q = select(Match).where(Match.candidate_id == cand.id)
        if job_ids is not None:
            existing_q = existing_q.where(Match.job_id.in_(job_ids))
        existing = {m.job_id: m for m in db.scalars(existing_q)}

        for job in jobs:
            r = score_match(cand, job)
            counts["pairs"] += 1
            match = existing.get(job.id)
            if match is None:
                db.add(Match(candidate_id=cand.id, job_id=job.id, score=r.score,
                             matched_skills=r.matched_skills, missing_skills=r.missing_skills,
                             breakdown=r.breakdown, explanation=r.explanation))
                counts["created"] += 1
                continue
            if match.score != r.score:
                match.previous_score = match.score
                counts["changed"] += 1
                changes.append({"candidate_id": cand.id, "job_id": job.id, "job_title": job.title,
                                "old": match.score, "new": r.score})
            else:
                counts["unchanged"] += 1
            # Always refresh the details: the score can stay equal while e.g. the city text changed.
            match.score = r.score
            match.matched_skills = r.matched_skills
            match.missing_skills = r.missing_skills
            match.breakdown = r.breakdown
            match.explanation = r.explanation
            match.computed_at = utcnow()
        db.commit()
        on_progress(i, len(candidates))

    changes.sort(key=lambda c: abs(c["new"] - c["old"]), reverse=True)
    return {**counts, "biggest_changes": changes[:10]}


# ---------------------------------------------------------------- top-10 queries
def top_jobs_for_candidate(db: Session, candidate_id: str, limit: int = 10) -> list[Match]:
    return db.scalars(
        select(Match).where(Match.candidate_id == candidate_id)
        .order_by(Match.score.desc(), Match.job_id).limit(limit)  # job_id: a stable tie-break
    ).all()


def top_candidates_for_job(db: Session, job_id: str, limit: int = 10) -> list[Match]:
    return db.scalars(
        select(Match).where(Match.job_id == job_id)
        .order_by(Match.score.desc(), Match.candidate_id).limit(limit)
    ).all()


# ---------------------------------------------------------------- custom weights (not stored)
def rank_jobs_on_the_fly(db: Session, candidate: Candidate, weights: ScoringWeights,
                         limit: int = 10) -> list[tuple[Job, MatchResult]]:
    """Score one candidate against every job with custom weights, best first. Nothing is saved
    (decision 7.10), so one user's weight sliders never change anyone else's stored scores."""
    scored = [(job, score_match(candidate, job, weights)) for job in db.scalars(select(Job))]
    scored.sort(key=lambda pair: (-pair[1].score, pair[0].id))
    return scored[:limit]


def rank_candidates_on_the_fly(db: Session, job: Job, weights: ScoringWeights,
                               limit: int = 10) -> list[tuple[Candidate, MatchResult]]:
    scored = [(cand, score_match(cand, job, weights)) for cand in db.scalars(select(Candidate))]
    scored.sort(key=lambda pair: (-pair[1].score, pair[0].id))
    return scored[:limit]


# ---------------------------------------------------------------- queuing a re-match
def enqueue_match(db: Session, *, candidate_ids: list[str] | None = None, job_ids: list[str] | None = None,
                  created_by: str | None = None, reason: str = "") -> Task:
    """Queue a 'match' task. Used by the crawl and resume tasks and by POST /tasks/match."""
    params = {"candidate_ids": candidate_ids, "job_ids": job_ids, "reason": reason}
    return create_task(db, TaskType.match, params, created_by)
