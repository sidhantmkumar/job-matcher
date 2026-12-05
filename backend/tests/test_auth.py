from app.crypto import lookup_hash
from app.db import SessionLocal
from app.models import Candidate


def test_seeded_recruiter_can_log_in(client):
    r = client.post("/auth/login", data={"username": "recruiter@example.com", "password": "recruiter123"})
    assert r.status_code == 200
    body = r.json()
    assert body["user"]["role"] == "recruiter"
    assert body["access_token"]


def test_wrong_password_and_unknown_email_give_same_error(client):
    a = client.post("/auth/login", data={"username": "recruiter@example.com", "password": "nope"})
    b = client.post("/auth/login", data={"username": "ghost@example.com", "password": "nope"})
    assert a.status_code == b.status_code == 401
    assert a.json() == b.json()


def test_lockout_after_repeated_failures(client):
    for _ in range(5):
        client.post("/auth/login", data={"username": "recruiter@example.com", "password": "bad"})
    # Even the correct password is refused while locked out.
    r = client.post("/auth/login", data={"username": "recruiter@example.com", "password": "recruiter123"})
    assert r.status_code == 429


def test_no_token_and_bad_token_are_rejected(client):
    assert client.get("/auth/me").status_code == 401
    assert client.get("/auth/me", headers={"Authorization": "Bearer garbage"}).status_code == 401


def test_register_creates_candidate_only(client):
    r = client.post("/auth/register", json={"email": "New@Example.com", "password": "longenough"})
    assert r.status_code == 201
    assert r.json()["user"]["role"] == "candidate"
    assert r.json()["user"]["email"] == "new@example.com"
    dup = client.post("/auth/register", json={"email": "new@example.com", "password": "longenough"})
    assert dup.status_code == 409


def test_register_rejects_short_password(client):
    r = client.post("/auth/register", json={"email": "x@example.com", "password": "short"})
    assert r.status_code == 422


def test_register_links_existing_candidate_profile(client):
    with SessionLocal() as db:
        cand = Candidate(name="Jane", email="jane@example.com", email_hash=lookup_hash("jane@example.com"))
        db.add(cand)
        db.commit()
        cand_id = cand.id
    r = client.post("/auth/register", json={"email": "JANE@example.com", "password": "longenough"})
    assert r.json()["user"]["candidate_id"] == cand_id


def test_role_checks(client, admin_headers, recruiter_headers, candidate_headers):
    assert client.get("/users", headers=admin_headers).status_code == 200
    assert client.get("/users", headers=recruiter_headers).status_code == 403
    assert client.get("/users", headers=candidate_headers).status_code == 403

    r = client.post(
        "/users",
        headers=admin_headers,
        json={"email": "rec2@example.com", "password": "password1", "role": "recruiter"},
    )
    assert r.status_code == 201 and r.json()["role"] == "recruiter"


def test_startup_warns_about_demo_keys(monkeypatch):
    from cryptography.fernet import Fernet

    import app.crypto as crypto
    from app.config import Settings

    demo = Settings(pii_encryption_key="change-me-generate-a-real-fernet-key", secret_key="change-me-long-random-string")
    monkeypatch.setattr(crypto, "get_settings", lambda: demo)
    assert len(crypto.key_warnings()) == 2
    real = Settings(pii_encryption_key=Fernet.generate_key().decode(), secret_key="x" * 48)
    monkeypatch.setattr(crypto, "get_settings", lambda: real)
    assert crypto.key_warnings() == []
