"""Login, self-registration (candidates) and user management (admin)."""
from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.security import OAuth2PasswordRequestForm
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.audit import audit
from app.crypto import lookup_hash
from app.db import get_db
from app.deps import admin_only, get_current_user
from app.models import Candidate, Role, User
from app.schemas import RegisterIn, TokenOut, UserCreate, UserOut
from app.security import create_access_token, hash_password, login_limiter, verify_password

router = APIRouter(tags=["auth"])


def _token_for(user: User) -> TokenOut:
    return TokenOut(access_token=create_access_token(user.id, user.role.value), user=UserOut.model_validate(user))


@router.post("/auth/login", response_model=TokenOut)
def login(form: OAuth2PasswordRequestForm = Depends(), db: Session = Depends(get_db)):
    """OAuth2 password form (username = email), so the Swagger 'Authorize' button works."""
    email = form.username.strip().lower()
    if login_limiter.is_blocked(email):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Too many failed logins; try again in 15 minutes")
    user = db.scalar(select(User).where(User.email == email))
    if user is None or not verify_password(form.password, user.password_hash):
        login_limiter.record_failure(email)
        # Same message for unknown email and wrong password: doesn't reveal which emails exist.
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "Incorrect email or password")
    login_limiter.reset(email)
    return _token_for(user)


@router.post("/auth/register", response_model=TokenOut, status_code=201)
def register(body: RegisterIn, db: Session = Depends(get_db)):
    """Candidate self sign-up. If a recruiter already uploaded this person's resume,
    the account is linked to that existing candidate profile (matched by email hash)."""
    email = body.email.lower()
    existing_candidate = db.scalar(select(Candidate).where(Candidate.email_hash == lookup_hash(email)))
    user = User(
        email=email,
        password_hash=hash_password(body.password),
        role=Role.candidate,
        candidate_id=existing_candidate.id if existing_candidate else None,
    )
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    return _token_for(user)


@router.get("/auth/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.get("/users", response_model=list[UserOut])
def list_users(db: Session = Depends(get_db), _: User = Depends(admin_only)):
    return db.scalars(select(User).order_by(User.created_at)).all()


@router.post("/users", response_model=UserOut, status_code=201)
def create_user(body: UserCreate, db: Session = Depends(get_db), admin: User = Depends(admin_only)):
    user = User(email=body.email.lower(), password_hash=hash_password(body.password), role=body.role)
    db.add(user)
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, "An account with this email already exists")
    audit(db, admin, "create_user", f"{user.id}:{user.role.value}")
    return user
