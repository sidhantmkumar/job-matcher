"""The 'resume' background task: parse every uploaded file; one bad file never stops the rest."""
from app.db import SessionLocal
from app.matching.engine import enqueue_match
from app.models import TaskType, User
from app.resumes.pdf_text import ResumeTextError
from app.resumes.service import ingest_resume
from app.tasks.registry import task_handler


@task_handler(TaskType.resume)
def run_resume_task(ctx) -> dict:
    files = ctx.params.get("files", [])
    ctx.set_progress(0, total=len(files))
    counts = {"created": 0, "new_version": 0, "duplicate": 0, "failed": 0, "ocr_used": 0}
    results = []
    changed_candidates: list[str] = []  # created or new version -> needs (re)scoring
    match_task_id = None
    with SessionLocal() as db:
        uploader = db.get(User, ctx.params["uploaded_by"]) if ctx.params.get("uploaded_by") else None
        try:
            for i, file in enumerate(files, start=1):
                ctx.check_cancelled()
                name = file["original_filename"]
                try:
                    outcome = ingest_resume(db, file, uploader)
                except ResumeTextError as exc:
                    db.rollback()
                    counts["failed"] += 1
                    results.append({"file": name, "outcome": "failed", "error": str(exc)})
                    ctx.warn(f"{name}: {exc}")
                except Exception as exc:  # noqa: BLE001 - parser bug on one file must not lose the others
                    db.rollback()
                    counts["failed"] += 1
                    results.append({"file": name, "outcome": "failed", "error": f"Unexpected error: {type(exc).__name__}"})
                    ctx.error(f"{name}: unexpected {type(exc).__name__}: {exc}")
                else:
                    counts[outcome["outcome"]] += 1
                    counts["ocr_used"] += bool(outcome.get("parsed_with_ocr"))
                    results.append({"file": name, **outcome})
                    if outcome["outcome"] in ("created", "new_version"):
                        changed_candidates.append(outcome["candidate_id"])
                    extra = f" (OCR)" if outcome.get("parsed_with_ocr") else ""
                    warn = f"; warnings: {', '.join(outcome['warnings'])}" if outcome.get("warnings") else ""
                    ctx.log(f"{name}: {outcome['outcome']}{extra} -> candidate {outcome['candidate_id']} "
                            f"v{outcome['version_no']}{warn}")
                ctx.set_progress(i)
        finally:
            # Also after a cancel: resumes saved so far are real and deserve scores.
            if changed_candidates:
                task = enqueue_match(db, candidate_ids=sorted(set(changed_candidates)),
                                     created_by=ctx.params.get("uploaded_by"), reason=f"resume upload {ctx.task_id}")
                match_task_id = task.id
                ctx.log(f"Queued match task {task.id} for {len(set(changed_candidates))} candidate(s)")
    return {**counts, "files": results, "match_task_id": match_task_id}
