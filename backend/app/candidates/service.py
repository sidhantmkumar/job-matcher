"""Candidate data rules in one place: who may see what, rollback, deletion and retention.

Who may see a candidate:
* staff (admin, recruiter) -> any candidate; full contact details; every view is audit-logged
* a candidate user          -> only their own profile; anyone else's id gives 404 (not 403),
                               so they can't find out which ids exist
"""
import logging
import time
from datetime import timedelta
from pathlib import Path

from fastapi import HTTPException, status
from sqlalchemy import delete, select, update
from sqlalchemy.orm import Session

from app.audit import audit
from app.config import get_settings
from app.crypto import mask_email, mask_phone
from app.matching.engine import enqueue_match
from app.models import Candidate, Match, ResumeVersion, Role, User, utcnow
from app.resumes.service import apply_version
from app.schemas import CandidateOut, ResumeVersionOut

log = logging.getLogger(__name__)
ORPHAN_GRACE = timedelta(days=7)  # uploaded files that never became a version (parse failed)


def is_staff(user: User) -> bool:
    return user.role in (Role.admin, Role.recruiter)


def get_visible_candidate(db: Session, candidate_id: str, user: User) -> Candidate:
    cand = db.get(Candidate, candidate_id)
    if cand is None or (not is_staff(user) and user.candidate_id != candidate_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Candidate not found")
    return cand


def own_candidate(db: Session, user: User) -> Candidate:
    """The profile of a logged-in candidate (/me endpoints)."""
    if user.role != Role.candidate:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Only candidate accounts have a /me profile")
    cand = db.get(Candidate, user.candidate_id) if user.candidate_id else None
    if cand is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No resume uploaded yet: POST /resumes/upload first")
    return cand


def candidate_out(cand: Candidate, reveal_contact: bool) -> CandidateOut:
    out = CandidateOut.model_validate(cand)
    if not reveal_contact:
        out.email, out.phone = mask_email(out.email), mask_phone(out.phone)
    return out


def view_candidate(db: Session, cand: Candidate, user: User) -> CandidateOut:
    """Detail view. Staff see contact details, and that access is written to the audit log."""
    if is_staff(user):
        audit(db, user, "view_candidate", cand.id)
    return candidate_out(cand, reveal_contact=True)  # staff, or the person themselves


# ---------------------------------------------------------------- versions
def list_versions(cand: Candidate) -> list[ResumeVersionOut]:
    out = []
    for v in sorted(cand.versions, key=lambda v: v.version_no, reverse=True):  # newest first
        parsed = v.parsed or {}
        out.append(ResumeVersionOut(
            id=v.id, version_no=v.version_no, original_filename=v.original_filename,
            parsed_with_ocr=v.parsed_with_ocr, uploaded_at=v.uploaded_at, is_current=v.id == cand.current_version_id,
            file_retained=v.stored_path is not None, skills=parsed.get("skills", []),
            years_experience=parsed.get("years_experience"), current_title=parsed.get("current_title"),
        ))
    return out


def activate_version(db: Session, cand: Candidate, version_id: str, user: User) -> str:
    """Rollback (or roll forward): make an older version current again, then re-score.
    Works even after the raw PDF was purged, because each version keeps its parsed snapshot.
    Returns the id of the queued match task."""
    version = db.get(ResumeVersion, version_id)
    if version is None or version.candidate_id != cand.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Version not found")
    if version.id == cand.current_version_id:
        raise HTTPException(status.HTTP_409_CONFLICT, "This version is already the current one")
    apply_version(db, cand, version)
    db.commit()
    audit(db, user, "activate_version", f"{cand.id}:v{version.version_no}")
    task = enqueue_match(db, candidate_ids=[cand.id], created_by=user.id,
                         reason=f"switched to resume v{version.version_no}")
    return task.id


# ---------------------------------------------------------------- right to be forgotten
def _remove_file(path: str | None) -> bool:
    if not path:
        return False
    try:
        Path(path).unlink(missing_ok=True)
        return True
    except OSError as exc:  # a locked file must not stop the deletion of the data
        log.warning("Could not delete %s: %s", Path(path).name, exc)
        return False


def delete_candidate(db: Session, cand: Candidate, user: User) -> dict:
    """Delete the profile, every resume version and its PDF file, and all matches.

    Deleted explicitly (not left to database cascades) so it works the same on SQLite,
    where foreign-key cascades are off by default, and on Postgres.
    """
    cand_id = cand.id
    files = sum(_remove_file(v.stored_path) for v in cand.versions)
    matches = db.execute(delete(Match).where(Match.candidate_id == cand_id)).rowcount
    versions = len(cand.versions)
    db.execute(update(User).where(User.candidate_id == cand_id).values(candidate_id=None))
    db.delete(cand)  # its versions go with it (cascade="all, delete-orphan" on the relationship)
    db.commit()
    audit(db, user, "delete_candidate", cand_id)  # the id only: no personal data in the audit log
    return {"candidate_id": cand_id, "versions_deleted": versions, "files_deleted": files,
            "matches_deleted": matches}


# ---------------------------------------------------------------- retention
def purge_raw_files(db: Session, days: int | None = None) -> dict:
    """Delete raw resume PDFs older than RAW_PDF_RETENTION_DAYS. The parsed data stays, so
    matching, history and rollback keep working; only the original file is gone.
    Also deletes uploaded files that never became a version (parse failed) after ORPHAN_GRACE."""
    days = get_settings().raw_pdf_retention_days if days is None else days
    cutoff = utcnow() - timedelta(days=days)
    old = db.scalars(select(ResumeVersion).where(ResumeVersion.stored_path.is_not(None),
                                                 ResumeVersion.uploaded_at < cutoff)).all()
    for v in old:
        _remove_file(v.stored_path)
        v.stored_path = None
    db.commit()

    known = {Path(p).name for p in db.scalars(select(ResumeVersion.stored_path)
                                              .where(ResumeVersion.stored_path.is_not(None)))}
    orphans = 0
    upload_dir = Path(get_settings().upload_dir)
    if upload_dir.is_dir():
        orphan_cutoff = time.time() - ORPHAN_GRACE.total_seconds()
        for f in upload_dir.glob("*.pdf"):
            if f.name not in known and f.stat().st_mtime < orphan_cutoff:
                orphans += _remove_file(str(f))
    return {"retention_days": days, "version_files_deleted": len(old), "orphan_files_deleted": orphans}
