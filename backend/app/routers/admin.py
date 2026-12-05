"""Admin tools for the privacy guardrails: run the retention purge now, read the audit log."""
from datetime import datetime

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, ConfigDict
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.audit import audit
from app.candidates.service import purge_raw_files
from app.db import get_db
from app.deps import admin_only
from app.models import AuditLog, User

router = APIRouter(prefix="/admin", tags=["admin"])


class AuditLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: str | None
    action: str
    target: str | None
    at: datetime


@router.post("/retention/purge", response_model=dict)
def run_retention_purge(
    days: int | None = Query(default=None, ge=0, le=3650,
                             description="Override RAW_PDF_RETENTION_DAYS for this run (0 = every raw PDF)"),
    db: Session = Depends(get_db),
    admin: User = Depends(admin_only),
):
    """Delete raw resume PDFs past the retention period now. The worker also runs this every hour."""
    result = purge_raw_files(db, days)
    audit(db, admin, "retention_purge", f"{result['version_files_deleted']}+{result['orphan_files_deleted']} files")
    return result


@router.get("/audit", response_model=list[AuditLogOut])
def read_audit_log(
    action: str | None = None,
    target: str | None = None,
    limit: int = Query(default=100, ge=1, le=1000),
    db: Session = Depends(get_db),
    _: User = Depends(admin_only),
):
    query = select(AuditLog)
    if action:
        query = query.where(AuditLog.action == action)
    if target:
        query = query.where(AuditLog.target == target)
    return db.scalars(query.order_by(AuditLog.id.desc()).limit(limit)).all()
