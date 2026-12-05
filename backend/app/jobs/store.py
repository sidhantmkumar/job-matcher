"""Saving jobs: insert new postings, update changed ones, never duplicate."""
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import Job
from app.normalize import job_fingerprint
from app.schemas import JobIn

_COMPARED_FIELDS = [f for f in JobIn.model_fields if f not in ("source",)]


def upsert_job(db: Session, job: JobIn) -> tuple[str, str]:
    """Upsert by fingerprint. Returns (outcome, job id); outcome is 'created', 'updated' or 'unchanged'.

    The id lets the crawl task re-score only the jobs that were created or updated.
    """
    fp = job_fingerprint(job.source, job.apply_url, job.title, job.company, job.location)
    existing = db.scalar(select(Job).where(Job.fingerprint == fp))
    data = job.model_dump()
    if existing is None:
        new = Job(fingerprint=fp, **data)
        db.add(new)
        db.commit()
        return "created", new.id
    changed = False
    for name in _COMPARED_FIELDS:
        if getattr(existing, name) != data[name]:
            setattr(existing, name, data[name])
            changed = True
    if changed:
        db.commit()
        return "updated", existing.id
    return "unchanged", existing.id


def save_job(db: Session, job: JobIn) -> str:
    """Same as upsert_job, outcome only."""
    return upsert_job(db, job)[0]
