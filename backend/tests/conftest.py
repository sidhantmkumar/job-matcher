"""Test setup: an isolated temporary SQLite database, no network, fresh tables per test."""
import os
import tempfile

# Must happen before any `app.*` import: the engine is created from settings at import time.
_tmpdir = tempfile.mkdtemp(prefix="jobmatcher-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{os.path.join(_tmpdir, 'test.db')}"
os.environ["SECRET_KEY"] = "test-secret"
os.environ["PII_ENCRYPTION_KEY"] = ""
os.environ["UPLOAD_DIR"] = os.path.join(_tmpdir, "uploads")
os.environ["SEED_ADMIN_EMAIL"] = "admin@example.com"
os.environ["SEED_ADMIN_PASSWORD"] = "admin123"
os.environ["SEED_RECRUITER_EMAIL"] = "recruiter@example.com"
os.environ["SEED_RECRUITER_PASSWORD"] = "recruiter123"
os.environ["CRAWLER_ALLOWED_DOMAINS"] = "realpython.github.io,mock-site,example.com,jobs.test,partner.test"

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.db import Base, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.security import login_limiter  # noqa: E402
from app.tasks import registry  # noqa: E402

# Register every task handler once, up front. The fixture below restores this registry after
# each test; a handler module first imported *inside* a test would otherwise be dropped and
# never re-register (Python imports a module only once).
registry.load_handlers()


@pytest.fixture(autouse=True)
def fresh_db():
    from app import models  # noqa: F401

    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    login_limiter._failures.clear()
    saved_handlers = dict(registry._HANDLERS)
    yield
    registry._HANDLERS.clear()
    registry._HANDLERS.update(saved_handlers)


@pytest.fixture
def client():
    with TestClient(app) as c:  # runs lifespan -> seeds admin + recruiter
        yield c


def _login(client, email, password) -> dict:
    r = client.post("/auth/login", data={"username": email, "password": password})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest.fixture
def recruiter_headers(client):
    return _login(client, "recruiter@example.com", "recruiter123")


@pytest.fixture
def admin_headers(client):
    return _login(client, "admin@example.com", "admin123")


@pytest.fixture
def candidate_headers(client):
    r = client.post("/auth/register", json={"email": "cand@example.com", "password": "candpass1"})
    assert r.status_code == 201, r.text
    return {"Authorization": f"Bearer {r.json()['access_token']}"}
