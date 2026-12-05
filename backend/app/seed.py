"""Create the demo admin and recruiter on first start (credentials from .env)."""
import logging

from sqlalchemy import select

from app.config import get_settings
from app.db import SessionLocal
from app.models import Role, User
from app.security import hash_password

log = logging.getLogger(__name__)


def seed_users() -> None:
    settings = get_settings()
    wanted = [
        (settings.seed_admin_email, settings.seed_admin_password, Role.admin),
        (settings.seed_recruiter_email, settings.seed_recruiter_password, Role.recruiter),
    ]
    with SessionLocal() as db:
        for email, password, role in wanted:
            if not email or not password:
                continue
            email = email.lower()
            if db.scalar(select(User).where(User.email == email)) is None:
                db.add(User(email=email, password_hash=hash_password(password), role=role))
                log.info("Seeded %s user %s", role.value, email)
        db.commit()
