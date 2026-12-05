"""Turning one stored PDF into a candidate + resume version.

Who does a resume belong to?
* uploaded by a CANDIDATE user  -> always their own profile (created and linked on first upload)
* uploaded by staff             -> the candidate with the same email (new version), else a new candidate
* same file uploaded again      -> skipped as a duplicate (nothing changed)
"""
from datetime import date

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.crypto import lookup_hash
from app.models import Candidate, ResumeVersion, Role, User
from app.resumes.parser import parse_resume
from app.resumes.pdf_text import extract_text
from app.schemas import CandidateParsed

PROFILE_FIELDS = ("name", "email", "phone", "city", "current_title", "skills", "years_experience",
                  "education", "summary", "source_file", "parsed_with_ocr")


def _resolve_candidate(db: Session, parsed: CandidateParsed, uploader: User | None) -> tuple[Candidate, bool]:
    """Returns (candidate, created)."""
    if uploader is not None and uploader.role == Role.candidate:
        if uploader.candidate_id:
            return db.get(Candidate, uploader.candidate_id), False
        cand = Candidate()
        db.add(cand)
        db.flush()
        uploader.candidate_id = cand.id
        return cand, True
    if parsed.email:
        existing = db.scalar(select(Candidate).where(Candidate.email_hash == lookup_hash(parsed.email)))
        if existing:
            return existing, False
    cand = Candidate()
    db.add(cand)
    db.flush()
    return cand, True


def apply_version(db: Session, candidate: Candidate, version: ResumeVersion) -> None:
    """Make `version` the candidate's current profile (also used for rollback)."""
    data = CandidateParsed(**version.parsed)
    for field in PROFILE_FIELDS:
        value = getattr(data, field)
        if field == "education":
            value = [e.model_dump() for e in value]
        setattr(candidate, field, value)
    new_hash = lookup_hash(data.email)
    if new_hash and new_hash != candidate.email_hash:
        owner = db.scalar(select(Candidate.id).where(Candidate.email_hash == new_hash))
        # The unique email hash can only belong to one profile; don't steal it from another.
        candidate.email_hash = new_hash if owner in (None, candidate.id) else candidate.email_hash
    candidate.current_version_id = version.id


def ingest_resume(db: Session, file: dict, uploader: User | None, today: date | None = None) -> dict:
    """Parse one stored PDF and save it. Raises ResumeTextError for unreadable files."""
    duplicate = db.scalar(select(ResumeVersion).where(ResumeVersion.file_sha256 == file["sha256"]))
    if duplicate is not None and (uploader is None or uploader.role != Role.candidate
                                  or duplicate.candidate_id == uploader.candidate_id):
        return {"outcome": "duplicate", "candidate_id": duplicate.candidate_id,
                "version_no": duplicate.version_no, "warnings": ["Identical file was already uploaded"]}

    text = extract_text(file["stored_path"])
    parsed = parse_resume(text, file["original_filename"], today=today)

    candidate, created = _resolve_candidate(db, parsed, uploader)
    next_no = (db.scalar(select(func.max(ResumeVersion.version_no))
                         .where(ResumeVersion.candidate_id == candidate.id)) or 0) + 1
    previous_skills = set(candidate.skills or [])
    previous_years = candidate.years_experience
    version = ResumeVersion(
        candidate_id=candidate.id,
        version_no=next_no,
        original_filename=file["original_filename"],
        stored_path=file["stored_path"],
        file_sha256=file["sha256"],
        parsed=parsed.model_dump(mode="json"),
        parsed_with_ocr=parsed.parsed_with_ocr,
        uploaded_by=uploader.id if uploader else None,
    )
    db.add(version)
    db.flush()
    apply_version(db, candidate, version)
    db.commit()

    changes = None
    if not created:
        now_skills = set(candidate.skills or [])
        changes = {
            "skills_added": sorted(now_skills - previous_skills),
            "skills_removed": sorted(previous_skills - now_skills),
            "years_before": previous_years,
            "years_after": candidate.years_experience,
        }
    return {
        "outcome": "created" if created else "new_version",
        "candidate_id": candidate.id,
        "version_no": next_no,
        "layout": text.layout,
        "parsed_with_ocr": parsed.parsed_with_ocr,
        "warnings": parsed.warnings,
        "changes": changes,
    }
