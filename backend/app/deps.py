"""FastAPI dependencies: current user and role checks."""
from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Role, User
from app.security import decode_access_token

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/auth/login")


def get_current_user(token: str = Depends(oauth2_scheme), db: Session = Depends(get_db)) -> User:
    unauthorized = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid or expired token",
        headers={"WWW-Authenticate": "Bearer"},
    )
    payload = decode_access_token(token)
    if not payload:
        raise unauthorized
    # Load from the DB on every request so a deleted user loses access immediately
    # and a role change takes effect without waiting for the token to expire.
    user = db.get(User, payload.get("sub"))
    if user is None:
        raise unauthorized
    return user


def require_roles(*roles: Role):
    """Usage: user: User = Depends(require_roles(Role.admin, Role.recruiter))"""

    def checker(user: User = Depends(get_current_user)) -> User:
        if user.role not in roles:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Not allowed for your role")
        return user

    return checker


staff_only = require_roles(Role.admin, Role.recruiter)
admin_only = require_roles(Role.admin)
