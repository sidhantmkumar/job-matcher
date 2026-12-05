"""Resume upload. Files are checked immediately (clear per-file errors in the response);
parsing runs in the background task so large batches don't block the request."""
from fastapi import APIRouter, Depends, File, HTTPException, UploadFile, status
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import get_db
from app.deps import get_current_user
from app.models import Role, TaskType, User
from app.resumes.validation import UploadRejected, safe_display_name, store_upload
from app.schemas import TaskOut
from app.tasks.service import create_task

router = APIRouter(prefix="/resumes", tags=["resumes"])
_CHUNK = 1024 * 1024


class RejectedFile(BaseModel):
    filename: str
    reason: str


class UploadResult(BaseModel):
    task: TaskOut | None
    accepted: list[str]
    rejected: list[RejectedFile]


async def _read_capped(upload: UploadFile, max_bytes: int) -> bytes:
    """Read at most max_bytes + 1, so an oversized upload is refused without loading it all."""
    chunks, size = [], 0
    while chunk := await upload.read(_CHUNK):
        size += len(chunk)
        chunks.append(chunk)
        if size > max_bytes:
            break
    return b"".join(chunks)


@router.post("/upload", response_model=UploadResult, status_code=201)
async def upload_resumes(
    files: list[UploadFile] = File(..., description="One or more PDF resumes (max 20 MB each)"),
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
):
    """Staff: upload many resumes. Candidates: upload (or update) their own resume - one file."""
    settings = get_settings()
    if user.role == Role.candidate and len(files) != 1:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Candidates upload one resume at a time")
    if len(files) > settings.max_files_per_upload:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, f"At most {settings.max_files_per_upload} files per upload")

    accepted, rejected = [], []
    max_bytes = settings.max_upload_mb * 1024 * 1024
    for upload in files:
        name = safe_display_name(upload.filename)
        data = await _read_capped(upload, max_bytes)
        try:
            stored = store_upload(data, name)
        except UploadRejected as exc:
            rejected.append(RejectedFile(filename=name, reason=str(exc)))
            continue
        accepted.append(stored)

    task = None
    if accepted:
        task = create_task(
            db,
            TaskType.resume,
            {"files": [vars(f) for f in accepted], "uploaded_by": user.id},
            user.id,
        )
    if not accepted and rejected:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY,
                            {"message": "No valid PDF uploaded", "rejected": [r.model_dump() for r in rejected]})
    return UploadResult(task=task, accepted=[f.original_filename for f in accepted], rejected=rejected)
