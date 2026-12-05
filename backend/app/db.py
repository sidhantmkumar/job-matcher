"""Database engine, session factory and declarative base."""
from collections.abc import Iterator

from sqlalchemy import create_engine, text
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import get_settings


class Base(DeclarativeBase):
    pass


def _make_engine():
    url = get_settings().resolved_database_url
    kwargs = {"pool_pre_ping": True}
    if url.startswith("sqlite"):
        # API and worker threads share the SQLite file in local dev.
        kwargs["connect_args"] = {"check_same_thread": False}
    return create_engine(url, **kwargs)


engine = _make_engine()
SessionLocal = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)


def get_db() -> Iterator[Session]:
    """FastAPI dependency: one session per request."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# Any fixed number works: it just has to be the same in every process that creates tables.
_INIT_LOCK_ID = 7_310_001


def init_db() -> None:
    """Create tables. (Schema is small and new; create_all instead of migrations - see README.)

    In docker compose the api and the worker start at the same moment and both call this.
    On Postgres two parallel CREATE TABLE / CREATE TYPE can crash one of them, so we take a
    Postgres advisory lock first: the second process waits, then sees the tables already exist.
    The lock is released automatically when the transaction ends. SQLite needs no lock.
    """
    from app import models  # noqa: F401  - registers the tables on Base.metadata

    with engine.begin() as conn:
        if conn.dialect.name == "postgresql":
            conn.execute(text("SELECT pg_advisory_xact_lock(:id)"), {"id": _INIT_LOCK_ID})
        Base.metadata.create_all(bind=conn)
