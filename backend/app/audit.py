"""Audit trail for sensitive actions (viewing / exporting / deleting candidate data, user admin)."""
from sqlalchemy.orm import Session

from app.models import AuditLog, User


def audit(db: Session, user: User | None, action: str, target: str | None = None, commit: bool = True) -> None:
    db.add(AuditLog(user_id=user.id if user else None, action=action, target=target))
    if commit:
        db.commit()
