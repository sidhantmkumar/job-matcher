"""CSV / JSON exports of jobs, candidates and matches (staff only, every export audit-logged).

Contact details in candidate exports are masked unless an ADMIN asks for them explicitly with
include_contact=true. An export file leaves our control (email attachments, laptops), so the
default is the safe one.
"""
import csv
import io
import json
from datetime import date, datetime
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Query, status
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.candidates.service import candidate_out
from app.db import get_db
from app.deps import staff_only
from app.matching.engine import top_jobs_for_candidate
from app.models import Candidate, Job, Role, User
from app.queries import candidate_query, job_query

router = APIRouter(prefix="/export", tags=["export"])
Format = Literal["csv", "json"]

_FORMULA_START = ("=", "+", "-", "@", "\t", "\r")


def _cell(value):
    """One CSV cell. Lists become "a; b". Text starting with = + - @ gets a leading apostrophe,
    so Excel shows it as text instead of running it as a formula: scraped job text is
    untrusted, and "=HYPERLINK(...)" in a title would otherwise execute (CSV injection)."""
    if value is None:
        return ""
    if isinstance(value, list):
        value = "; ".join(str(v) for v in value)
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        return value  # numbers stay numbers, even negative ones
    value = str(value)
    return "'" + value if value.startswith(_FORMULA_START) else value


def _respond(rows: list[dict], columns: list[str], fmt: Format, name: str) -> Response:
    stamp = date.today().isoformat()
    if fmt == "json":
        body = json.dumps(rows, ensure_ascii=False, indent=2, default=str)
        media, ext = "application/json", "json"
    else:
        buf = io.StringIO()
        writer = csv.writer(buf)
        writer.writerow(columns)
        for row in rows:
            writer.writerow([_cell(row.get(c)) for c in columns])
        body = "﻿" + buf.getvalue()  # BOM: Excel then opens UTF-8 (₹, é) correctly
        media, ext = "text/csv; charset=utf-8", "csv"
    return Response(body, media_type=media,
                    headers={"Content-Disposition": f'attachment; filename="{name}-{stamp}.{ext}"'})


JOB_COLUMNS = ["job_id", "title", "company", "location", "is_remote", "job_type", "salary_min", "salary_max",
               "salary_currency", "salary_period", "posted_date", "required_skills", "nice_to_have_skills",
               "min_experience_years", "description", "apply_url", "source", "source_url"]


@router.get("/jobs")
def export_jobs(
    format: Format = "csv",
    q: str | None = None,
    skill: list[str] = Query(default=[]),
    city: str | None = None,
    remote: bool | None = None,
    source: str | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(staff_only),
):
    """Same filters as GET /jobs."""
    jobs = db.scalars(job_query(q, skill, city, remote, source).order_by(Job.posted_date.desc().nulls_last(), Job.id))
    rows = [{c: (job.id if c == "job_id" else getattr(job, c)) for c in JOB_COLUMNS} for job in jobs]
    for row in rows:
        if isinstance(row["posted_date"], (date, datetime)):
            row["posted_date"] = row["posted_date"].isoformat()
    audit(db, user, "export_jobs", f"{format}:{len(rows)} rows")
    return _respond(rows, JOB_COLUMNS, format, "jobs")


CANDIDATE_COLUMNS = ["candidate_id", "name", "email", "phone", "city", "current_title", "skills",
                     "years_experience", "education", "summary", "parsed_with_ocr", "source_file", "updated_at"]


@router.get("/candidates")
def export_candidates(
    format: Format = "csv",
    include_contact: bool = Query(default=False, description="Admin only: real email/phone instead of masked"),
    q: str | None = None,
    skill: list[str] = Query(default=[]),
    city: str | None = None,
    min_years: float | None = None,
    db: Session = Depends(get_db),
    user: User = Depends(staff_only),
):
    if include_contact and user.role != Role.admin:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only an admin can export contact details")
    cands = db.scalars(candidate_query(q, skill, city, min_years).order_by(Candidate.name, Candidate.id))
    rows = []
    for c in cands:
        data = candidate_out(c, reveal_contact=include_contact).model_dump(mode="json")
        data["education"] = [", ".join(str(v) for v in e.values() if v) for e in data["education"]]
        rows.append({col: data.get(col) for col in CANDIDATE_COLUMNS})
    audit(db, user, "export_candidates", f"{format}:{len(rows)} rows:contact={'yes' if include_contact else 'masked'}")
    return _respond(rows, CANDIDATE_COLUMNS, format, "candidates")


MATCH_COLUMNS = ["candidate_id", "candidate_name", "rank", "score", "previous_score", "job_id", "job_title",
                 "company", "location", "matched_skills", "missing_skills", "explanation"]


@router.get("/matches")
def export_matches(
    format: Format = "csv",
    top: int = Query(default=10, ge=1, le=100, description="Best N jobs per candidate"),
    db: Session = Depends(get_db),
    user: User = Depends(staff_only),
):
    """The match table: each candidate's top N jobs (the brief's 'top-10 match table')."""
    jobs = {j.id: j for j in db.scalars(select(Job))}
    rows = []
    for cand in db.scalars(select(Candidate).order_by(Candidate.name, Candidate.id)):
        for rank, m in enumerate(top_jobs_for_candidate(db, cand.id, top), start=1):
            job = jobs[m.job_id]
            rows.append({"candidate_id": cand.id, "candidate_name": cand.name, "rank": rank, "score": m.score,
                         "previous_score": m.previous_score, "job_id": job.id, "job_title": job.title,
                         "company": job.company, "location": job.location, "matched_skills": m.matched_skills,
                         "missing_skills": m.missing_skills, "explanation": m.explanation})
    audit(db, user, "export_matches", f"{format}:{len(rows)} rows")
    return _respond(rows, MATCH_COLUMNS, format, "matches")
