"""FastAPI application entry point."""
import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI
from sqlalchemy import text

from app.crypto import key_warnings
from app.db import SessionLocal, init_db
from app.logging_setup import setup_logging
from app.routers import admin, auth, candidates, export, jobs, me, resumes, tasks
from app.seed import seed_users


@asynccontextmanager
async def lifespan(app: FastAPI):
    setup_logging()
    for warning in key_warnings():
        logging.getLogger("app.security").warning(warning)
    init_db()
    seed_users()
    yield


app = FastAPI(
    title="Job-Candidate Matching Platform",
    version="0.3.0",
    description=(
        "Crawls job postings, parses resumes and matches candidates to jobs with explainable scores.\n\n"
        "Click **Authorize** and log in with the demo recruiter from `.env` to try the endpoints."
    ),
    lifespan=lifespan,
)

app.include_router(auth.router)
app.include_router(tasks.router)
app.include_router(resumes.router)
app.include_router(jobs.router)
app.include_router(candidates.router)
app.include_router(me.router)
app.include_router(export.router)
app.include_router(admin.router)


@app.get("/health", tags=["system"])
def health() -> dict:
    """Liveness + database connectivity check."""
    with SessionLocal() as db:
        db.execute(text("SELECT 1"))
    return {"status": "ok", "database": "ok"}
