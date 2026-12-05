"""Step 8 REST API: search, detail, matches, versions/rollback, delete, /me, export, retention."""
import csv
import io
import os
import time
from datetime import timedelta
from pathlib import Path

import pytest

from app.config import get_settings
from app.db import SessionLocal
from app.matching.engine import rescore
from app.models import AuditLog, Candidate, Job, Match, ResumeVersion, Task, TaskType, User, utcnow


def _parsed(name, skills, years, title, email="asha@example.com"):
    return {"name": name, "email": email, "phone": "+91 98765 43210", "city": "Pune", "current_title": title,
            "skills": skills, "years_experience": years, "education": [], "summary": None,
            "source_file": f"{name}.pdf", "parsed_with_ocr": False, "warnings": []}


def _pdf(tmp_name: str) -> str:
    folder = Path(get_settings().upload_dir)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / tmp_name
    path.write_bytes(b"%PDF-1.4 test")
    return str(path)


@pytest.fixture
def data(client):
    """3 jobs, 2 candidates (Asha has 2 resume versions), all pairs scored."""
    with SessionLocal() as db:
        jobs = [
            Job(fingerprint="f1", title="Python Developer", company="Acme", source="devboard", location="Pune",
                description="Build APIs", required_skills=["Python", "Django"], nice_to_have_skills=["Docker"],
                min_experience_years=2),
            Job(fingerprint="f2", title="Frontend Engineer", company="Bolt", source="devboard", location="Remote",
                is_remote=True, required_skills=["JavaScript", "React"], nice_to_have_skills=[]),
            Job(fingerprint="f3", title="=HYPERLINK(\"http://evil\")", company="Evil", source="other",
                location="Mumbai", required_skills=["Java"], nice_to_have_skills=[]),
        ]
        asha = Candidate(name="Asha Rao", email="asha@example.com", phone="+91 98765 43210", city="Pune",
                         current_title="Backend Developer", skills=["Python", "Django", "Docker"], years_experience=3)
        ben = Candidate(name="Ben Lee", email="ben@example.com", phone="+44 7700 900123", city="London",
                        current_title="Frontend Developer", skills=["React", "JavaScript"], years_experience=1)
        db.add_all(jobs + [asha, ben])
        db.flush()
        v1 = ResumeVersion(candidate_id=asha.id, version_no=1, original_filename="asha_v1.pdf",
                           stored_path=_pdf("v1.pdf"), file_sha256="a" * 64,
                           parsed=_parsed("Asha Rao", ["Python"], 1, "Junior Developer"),
                           uploaded_at=utcnow() - timedelta(days=200))
        v2 = ResumeVersion(candidate_id=asha.id, version_no=2, original_filename="asha_v2.pdf",
                           stored_path=_pdf("v2.pdf"), file_sha256="b" * 64,
                           parsed=_parsed("Asha Rao", ["Python", "Django", "Docker"], 3, "Backend Developer"))
        db.add_all([v1, v2])
        db.flush()
        asha.current_version_id = v2.id
        db.commit()
        rescore(db)
        return {"jobs": [j.id for j in jobs], "asha": asha.id, "ben": ben.id, "v1": v1.id, "v2": v2.id,
                "v1_path": v1.stored_path, "v2_path": v2.stored_path}


def _link_candidate_user(candidate_id: str, email: str = "cand@example.com") -> None:
    with SessionLocal() as db:
        db.query(User).filter_by(email=email).one().candidate_id = candidate_id
        db.commit()


def _audit_actions() -> list[str]:
    with SessionLocal() as db:
        return [a.action for a in db.query(AuditLog).order_by(AuditLog.id)]


# ---------------------------------------------------------------- jobs
def test_job_search_filters(client, recruiter_headers, data):
    get = lambda **p: client.get("/jobs", params=p, headers=recruiter_headers).json()  # noqa: E731
    assert get()["total"] == 3
    assert [j["title"] for j in get(q="python")["items"]] == ["Python Developer"]
    assert get(skill="reactjs")["total"] == 1          # synonym normalised before searching
    assert get(skill="Java")["total"] == 1             # does NOT also match the JavaScript job
    assert get(skill=["Python", "Docker"])["total"] == 1  # nice-to-have counts, all skills must match
    assert get(city="pune")["total"] == 1
    assert get(remote=True)["items"][0]["title"] == "Frontend Engineer"
    assert get(q="100%")["total"] == 0                 # % is a literal character, not a wildcard
    page = get(limit=2, offset=2)
    assert page["total"] == 3 and len(page["items"]) == 1
    assert client.get("/jobs").status_code == 401


def test_job_detail_and_candidates_may_browse_jobs(client, candidate_headers, data):
    r = client.get(f"/jobs/{data['jobs'][0]}", headers=candidate_headers)
    assert r.status_code == 200 and r.json()["description"] == "Build APIs"
    assert client.get("/jobs/nope", headers=candidate_headers).status_code == 404


def test_job_detail_does_not_re_validate_stored_values(client, recruiter_headers, data):
    # Output schemas don't re-run input validators: an odd stored value is shown, not a 500.
    with SessionLocal() as db:
        db.get(Job, data["jobs"][0]).apply_url = "javascript:alert(1)"
        db.commit()
    r = client.get(f"/jobs/{data['jobs'][0]}", headers=recruiter_headers)
    assert r.status_code == 200 and r.json()["apply_url"] == "javascript:alert(1)"  # the UI won't link it


def test_job_matches_staff_only_and_custom_weights(client, recruiter_headers, candidate_headers, data):
    url = f"/jobs/{data['jobs'][0]}/matches"
    assert client.get(url, headers=candidate_headers).status_code == 403
    body = client.get(url, headers=recruiter_headers).json()
    assert body["custom_weights"] is False
    assert [i["candidate"]["name"] for i in body["items"]] == ["Asha Rao", "Ben Lee"]
    assert body["items"][0]["rank"] == 1 and body["items"][0]["score"] == 100
    assert "email" not in body["items"][0]["candidate"]  # lists carry no contact details

    custom = client.get(url, params={"w_required": 0, "w_nice": 0, "w_experience": 0, "w_location": 1},
                        headers=recruiter_headers).json()
    assert custom["custom_weights"] is True and custom["weights"]["location"] == 1
    assert custom["items"][0]["score"] == 100 and custom["items"][1]["score"] == 0  # Pune vs London
    bad = client.get(url, params={"w_required": 0, "w_nice": 0, "w_experience": 0, "w_location": 0},
                     headers=recruiter_headers)
    assert bad.status_code == 422


# ---------------------------------------------------------------- candidates
def test_candidate_search_is_staff_only_and_has_no_contact_details(client, recruiter_headers, candidate_headers, data):
    assert client.get("/candidates", headers=candidate_headers).status_code == 403
    body = client.get("/candidates", params={"skill": "react"}, headers=recruiter_headers).json()
    assert body["total"] == 1 and body["items"][0]["name"] == "Ben Lee"
    assert "email" not in body["items"][0] and "phone" not in body["items"][0]
    assert client.get("/candidates", params={"min_years": 2}, headers=recruiter_headers).json()["total"] == 1
    assert client.get("/candidates", params={"q": "frontend"}, headers=recruiter_headers).json()["total"] == 1


def test_candidate_detail_access_and_audit(client, recruiter_headers, candidate_headers, data):
    r = client.get(f"/candidates/{data['asha']}", headers=recruiter_headers)
    assert r.json()["email"] == "asha@example.com"   # staff see contact details...
    assert "view_candidate" in _audit_actions()       # ...and that is audit-logged

    _link_candidate_user(data["asha"])
    assert client.get(f"/candidates/{data['asha']}", headers=candidate_headers).status_code == 200
    assert client.get(f"/candidates/{data['ben']}", headers=candidate_headers).status_code == 404  # not 403


def test_candidate_matches_show_previous_score(client, recruiter_headers, data):
    with SessionLocal() as db:
        m = db.query(Match).filter_by(candidate_id=data["ben"], job_id=data["jobs"][0]).one()
        m.previous_score = 1.0
        db.commit()
    items = client.get(f"/candidates/{data['ben']}/matches", headers=recruiter_headers).json()["items"]
    assert items[0]["job"]["title"] == "Frontend Engineer"
    assert next(i for i in items if i["job_id"] == data["jobs"][0])["previous_score"] == 1.0
    assert len(client.get(f"/candidates/{data['ben']}/matches", params={"limit": 1},
                          headers=recruiter_headers).json()["items"]) == 1


def test_versions_and_rollback(client, recruiter_headers, data):
    base = f"/candidates/{data['asha']}/versions"
    versions = client.get(base, headers=recruiter_headers).json()
    assert [v["version_no"] for v in versions] == [2, 1] and versions[0]["is_current"]
    assert versions[1]["skills"] == ["Python"]

    r = client.post(f"{base}/{data['v1']}/activate", headers=recruiter_headers)
    assert r.status_code == 200
    with SessionLocal() as db:
        asha = db.get(Candidate, data["asha"])
        assert asha.skills == ["Python"] and asha.current_version_id == data["v1"]
        assert db.get(Task, r.json()["match_task_id"]).type == TaskType.match  # re-score queued
    assert client.post(f"{base}/{data['v1']}/activate", headers=recruiter_headers).status_code == 409
    other = client.post(f"/candidates/{data['ben']}/versions/{data['v1']}/activate", headers=recruiter_headers)
    assert other.status_code == 404  # a version of someone else


def test_delete_candidate_removes_everything(client, admin_headers, recruiter_headers, candidate_headers, data):
    _link_candidate_user(data["asha"])
    assert client.delete(f"/candidates/{data['asha']}", headers=recruiter_headers).status_code == 403
    r = client.delete(f"/candidates/{data['asha']}", headers=admin_headers)
    assert r.json() == {"candidate_id": data["asha"], "versions_deleted": 2, "files_deleted": 2,
                        "matches_deleted": 3}
    assert not os.path.exists(data["v1_path"]) and not os.path.exists(data["v2_path"])
    with SessionLocal() as db:
        assert db.get(Candidate, data["asha"]) is None
        assert db.query(ResumeVersion).filter_by(candidate_id=data["asha"]).count() == 0
        assert db.query(Match).filter_by(candidate_id=data["asha"]).count() == 0
        assert db.query(User).filter_by(email="cand@example.com").one().candidate_id is None
        audit = db.query(AuditLog).filter_by(action="delete_candidate").one()
        assert audit.target == data["asha"]  # id only, no name or email
    assert client.get(f"/candidates/{data['asha']}", headers=admin_headers).status_code == 404


# ---------------------------------------------------------------- /me
def test_me_endpoints(client, candidate_headers, recruiter_headers, data):
    assert client.get("/me/profile", headers=candidate_headers).status_code == 404  # no resume yet
    assert client.get("/me/profile", headers=recruiter_headers).status_code == 403
    _link_candidate_user(data["asha"])
    assert client.get("/me/profile", headers=candidate_headers).json()["phone"] == "+91 98765 43210"
    assert client.get("/me/matches", headers=candidate_headers).json()["items"][0]["score"] == 100
    assert len(client.get("/me/versions", headers=candidate_headers).json()) == 2
    r = client.post(f"/me/versions/{data['v1']}/activate", headers=candidate_headers)
    assert r.status_code == 200 and r.json()["current_version_id"] == data["v1"]


def test_delete_me_removes_profile_and_login(client, candidate_headers, data):
    _link_candidate_user(data["asha"])
    r = client.delete("/me", headers=candidate_headers)
    assert r.json()["account_deleted"] is True and r.json()["versions_deleted"] == 2
    with SessionLocal() as db:
        assert db.get(Candidate, data["asha"]) is None
    assert client.get("/auth/me", headers=candidate_headers).status_code == 401
    login = client.post("/auth/login", data={"username": "cand@example.com", "password": "candpass1"})
    assert login.status_code == 401


# ---------------------------------------------------------------- export
def _csv(response) -> list[dict]:
    return list(csv.DictReader(io.StringIO(response.content.decode("utf-8-sig"))))


def test_export_jobs_csv_blocks_formula_injection(client, recruiter_headers, candidate_headers, data):
    assert client.get("/export/jobs", headers=candidate_headers).status_code == 403
    r = client.get("/export/jobs", headers=recruiter_headers)
    assert r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    rows = _csv(r)
    assert len(rows) == 3
    evil = next(row for row in rows if row["company"] == "Evil")
    assert evil["title"].startswith("'=")   # shown as text in Excel, never run as a formula
    python = next(row for row in rows if row["company"] == "Acme")
    assert python["required_skills"] == "Python; Django"
    assert python["description"] == "Build APIs"  # the brief's minimum Job fields include the description
    assert client.get("/export/jobs", params={"format": "json", "remote": True},
                      headers=recruiter_headers).json()[0]["title"] == "Frontend Engineer"
    assert "export_jobs" in _audit_actions()


def test_export_candidates_masks_contact_unless_admin_asks(client, recruiter_headers, admin_headers, data):
    rows = _csv(client.get("/export/candidates", headers=recruiter_headers))
    asha = next(r for r in rows if r["name"] == "Asha Rao")
    assert asha["email"] == "a***@example.com" and asha["phone"] == "***10"
    assert "summary" in asha  # the brief's minimum Candidate fields include the summary
    assert client.get("/export/candidates", params={"include_contact": True},
                      headers=recruiter_headers).status_code == 403
    full = client.get("/export/candidates", params={"include_contact": True, "format": "json"},
                      headers=admin_headers).json()
    assert next(r for r in full if r["name"] == "Asha Rao")["email"] == "asha@example.com"
    with SessionLocal() as db:
        targets = [a.target for a in db.query(AuditLog).filter_by(action="export_candidates")]
    assert targets == ["csv:2 rows:contact=masked", "json:2 rows:contact=yes"]


def test_export_match_table(client, recruiter_headers, data):
    rows = _csv(client.get("/export/matches", params={"top": 2}, headers=recruiter_headers))
    assert len(rows) == 4  # 2 candidates x top 2
    first = rows[0]
    assert first["candidate_name"] == "Asha Rao" and first["rank"] == "1" and first["score"] == "100.0"


# ---------------------------------------------------------------- retention
def test_retention_purge_keeps_parsed_data(client, admin_headers, recruiter_headers, data):
    orphan = Path(_pdf("orphan.pdf"))
    fresh_orphan = Path(_pdf("fresh_orphan.pdf"))
    old = time.time() - 10 * 86400
    os.utime(orphan, (old, old))

    assert client.post("/admin/retention/purge", headers=recruiter_headers).status_code == 403
    r = client.post("/admin/retention/purge", headers=admin_headers).json()
    assert r == {"retention_days": 90, "version_files_deleted": 1, "orphan_files_deleted": 1}
    assert not os.path.exists(data["v1_path"]) and os.path.exists(data["v2_path"])   # only the 200-day-old one
    assert not orphan.exists() and fresh_orphan.exists()

    versions = client.get(f"/candidates/{data['asha']}/versions", headers=recruiter_headers).json()
    assert [v["file_retained"] for v in versions] == [True, False]
    # Rollback still works: the parsed snapshot is kept even though the PDF is gone.
    assert client.post(f"/candidates/{data['asha']}/versions/{data['v1']}/activate",
                       headers=recruiter_headers).status_code == 200
    assert client.get("/admin/audit", params={"action": "retention_purge"},
                      headers=admin_headers).json()[0]["target"] == "1+1 files"
