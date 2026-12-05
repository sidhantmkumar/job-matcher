"""Resume pipeline tests on saved PDFs (tests/fixtures/resumes) - no network, no Tesseract needed."""
import hashlib
import json
import shutil
from datetime import date
from pathlib import Path

import fitz
import pytest

from app.db import SessionLocal
from app.models import Candidate, ResumeVersion, Role, TaskStatus, User
from app.resumes import pdf_text
from app.resumes.parser import (
    find_education, find_phone, find_skills, parse_resume, split_sections, years_from_ranges,
)
from app.resumes.pdf_text import COLUMN_BREAK, ResumeTextError, extract_text
from app.resumes.service import ingest_resume
from app.resumes.validation import UploadRejected, safe_display_name, validate_pdf_bytes
from app.skills import get_taxonomy
from app.tasks.registry import load_handlers
from app.tasks.service import claim_next_task, run_task

DIR = Path(__file__).parent / "fixtures" / "resumes"
TRUTH = json.loads((DIR / "ground_truth.json").read_text(encoding="utf-8"))
TEXT_RESUMES = [t for t in TRUTH if t["layout"] != "scanned"]
SCANNED = [t for t in TRUTH if t["layout"] == "scanned"]
TODAY = date(2026, 12, 1)  # the generator's "today", so years are stable


def pdf(name: str) -> bytes:
    return (DIR / name).read_bytes()


# ------------------------------------------------------------------ upload validation
@pytest.mark.parametrize(
    "name, message",
    [
        ("bad_encrypted.pdf", "password-protected"),
        ("bad_corrupt.pdf", "Corrupt PDF"),
        ("bad_not_a_pdf.pdf", "Not a PDF"),
    ],
)
def test_bad_files_rejected_with_clear_message(name, message):
    with pytest.raises(UploadRejected, match=message):
        validate_pdf_bytes(pdf(name))


def test_size_and_empty_limits():
    with pytest.raises(UploadRejected, match="larger than 20 MB"):
        validate_pdf_bytes(b"%PDF-1.7\n" + b"0" * (20 * 1024 * 1024 + 1))
    with pytest.raises(UploadRejected, match="empty"):
        validate_pdf_bytes(b"")


def test_too_many_pages():
    doc = fitz.open()
    for _ in range(11):
        doc.new_page().insert_text((72, 72), "page")
    with pytest.raises(UploadRejected, match="11 pages"):
        validate_pdf_bytes(doc.tobytes())


def test_all_generated_resumes_are_valid():
    for t in TRUTH:
        assert validate_pdf_bytes(pdf(t["file"])) == 1


def test_display_name_cannot_be_a_path():
    assert safe_display_name("../../etc/passwd") == "passwd"
    assert safe_display_name("C:\\Users\\x\\My CV<script>.pdf") == "My CV_script_.pdf"


# ------------------------------------------------------------------ text extraction
def test_two_column_reading_order():
    two_col = next(t for t in TRUTH if t["layout"] == "two_column")
    result = extract_text(str(DIR / two_col["file"]))
    assert result.layout == "two_column"
    assert COLUMN_BREAK in result.text
    left, right = result.text.split(COLUMN_BREAK, 1)
    # Each column stays together: all skills in the left part, experience in the right part.
    assert "SKILLS" in left and "EXPERIENCE" in right
    assert "EXPERIENCE" not in left
    assert result.name_hint == two_col["name"]


def test_table_rows_are_joined_with_separators():
    table = next(t for t in TRUTH if t["layout"] == "table")
    result = extract_text(str(DIR / table["file"]))
    assert any(line.startswith("Core | ") for line in result.text.splitlines())


def test_scanned_without_ocr_is_flagged():
    with pytest.raises(ResumeTextError, match="flagged for manual review"):
        extract_text(str(DIR / SCANNED[0]["file"]), ocr_available=lambda: False)


def test_scanned_with_ocr_uses_ocr_text():
    t = SCANNED[0]
    fake_ocr_text = (f"{t['name']}\n{t['current_title']}\n{t['email']} | {t['phone']} | {t['city']}\n"
                     f"SKILLS\n{', '.join(t['skills'])}\n")
    result = extract_text(str(DIR / t["file"]), ocr=lambda page: fake_ocr_text, ocr_available=lambda: True)
    assert result.used_ocr and result.layout == "scanned"
    parsed = parse_resume(result, t["file"], today=TODAY)
    assert parsed.parsed_with_ocr
    assert parsed.name == t["name"] and parsed.email == t["email"] and parsed.city == t["city"]


# ------------------------------------------------------------------ field extraction vs ground truth
@pytest.mark.parametrize("truth", TEXT_RESUMES, ids=[t["file"] for t in TEXT_RESUMES])
def test_parse_matches_ground_truth(truth):
    parsed = parse_resume(extract_text(str(DIR / truth["file"])), truth["file"], today=TODAY)
    assert parsed.name == truth["name"]
    assert parsed.email == truth["email"]
    assert parsed.phone.replace(" ", "") == truth["phone"].replace(" ", "")
    assert parsed.city == truth["city"]
    assert parsed.current_title == truth["current_title"]
    assert abs(parsed.years_experience - truth["years_experience"]) <= 1
    assert set(get_taxonomy().normalize_list(truth["skills"])) <= set(parsed.skills)
    edu = parsed.education[0]
    assert (edu.degree, edu.institution, edu.year) == (
        truth["education"][0]["degree"], truth["education"][0]["institution"], truth["education"][0]["year"])
    assert parsed.summary and not parsed.parsed_with_ocr


# ------------------------------------------------------------------ parser units
def test_years_merges_overlapping_jobs():
    lines = ["Jan 2020 - Dec 2021", "Jun 2021 - Jun 2022", "2015 - 2016"]
    # 2020-01..2022-06 = 29 months (overlap counted once) + 2015-01..2016-12 = 23 months -> 52 months
    assert years_from_ranges(lines, today=TODAY) == round(52 / 12, 1)
    assert years_from_ranges(["03/2024 - Present"], today=TODAY) == round(33 / 12, 1)  # Mar 2024 -> Dec 2026
    assert years_from_ranges(["no dates here"], today=TODAY) is None


def test_graduate_without_dated_jobs_has_zero_years():
    from app.resumes.parser import find_years

    text = "SUMMARY\nRecent graduate eager to start a career in analytics.\nEXPERIENCE\nAcademic projects."
    assert find_years(split_sections(text), text) == 0.0
    assert find_years(split_sections("SUMMARY\nI build things."), "I build things.") is None  # unknown


@pytest.mark.skipif(not pdf_text.tesseract_available(), reason="Tesseract not installed")
@pytest.mark.parametrize("truth", SCANNED, ids=[t["file"] for t in SCANNED])
def test_real_ocr_on_scanned_resumes(truth):
    """Runs only where Tesseract is installed (Docker image, or a dev machine that has it)."""
    result = extract_text(str(DIR / truth["file"]))
    parsed = parse_resume(result, truth["file"], today=TODAY)
    assert result.used_ocr and parsed.parsed_with_ocr
    assert (parsed.name, parsed.email, parsed.city) == (truth["name"], truth["email"], truth["city"])
    assert abs(parsed.years_experience - truth["years_experience"]) <= 1
    assert set(get_taxonomy().normalize_list(truth["skills"])) <= set(parsed.skills)


def test_phone_ignores_dates_and_short_numbers():
    assert find_phone("Worked 2018 - 2020 at Acme, ID 12345") is None
    assert find_phone("Call +91 98765 43210 anytime") == "+91 98765 43210"


def test_skills_section_labels_and_prose():
    sections = split_sections("SKILLS\nLanguages: Python, golang; JS\nCategory | Skills\nTools | k8s, Docker\n"
                              "EXPERIENCE\nBuilt services with FastAPI and Redis")
    skills = find_skills(sections)
    assert skills[:5] == ["Python", "Go", "JavaScript", "Kubernetes", "Docker"]
    assert {"FastAPI", "Redis"} <= set(skills)              # found in experience prose
    assert not {"Category", "Skills", "Tools"} & set(skills)  # table labels dropped


def test_education_entries():
    entries = find_education(["B.Tech in Computer Science, IIT Bombay, 2019",
                              "M.Sc Data Science", "University of Edinburgh", "2021"])
    assert entries[0] == {"degree": "B.Tech in Computer Science", "institution": "IIT Bombay", "year": 2019}
    assert entries[1] == {"degree": "M.Sc Data Science", "institution": "University of Edinburgh", "year": 2021}


# ------------------------------------------------------------------ storage: candidates & versions
def _stored(name: str, tmp_path: Path) -> dict:
    target = tmp_path / name
    shutil.copy(DIR / name, target)
    return {"stored_path": str(target), "original_filename": name,
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}


def _with_changes(src: str, tmp_path: Path, old: str, new: str) -> dict:
    """Copy of a resume with one text line replaced (a 'newer version' of the same person)."""
    doc = fitz.open(DIR / src)
    page = doc[0]
    for rect in page.search_for(old):
        page.add_redact_annot(rect)
    page.apply_redactions()
    rect = page.search_for("SKILLS")[0]
    page.insert_text((rect.x0, rect.y1 + 11), new, fontsize=10)
    target = tmp_path / f"v2_{src}"
    doc.save(target)
    return {"stored_path": str(target), "original_filename": target.name,
            "sha256": hashlib.sha256(target.read_bytes()).hexdigest()}


def test_ingest_creates_then_versions_then_skips_duplicate(client, tmp_path):
    first = TEXT_RESUMES[0]
    with SessionLocal() as db:
        out1 = ingest_resume(db, _stored(first["file"], tmp_path), None, today=TODAY)
        assert out1["outcome"] == "created" and out1["version_no"] == 1

        again = ingest_resume(db, _stored(first["file"], tmp_path), None, today=TODAY)
        assert again["outcome"] == "duplicate"

        # Same person (same email), updated resume -> version 2 of the same candidate.
        v2 = _with_changes(first["file"], tmp_path, first["skills"][-1], "Kubernetes, Terraform")
        out2 = ingest_resume(db, v2, None, today=TODAY)
        assert out2["outcome"] == "new_version" and out2["candidate_id"] == out1["candidate_id"]
        assert out2["version_no"] == 2
        assert {"Kubernetes", "Terraform"} <= set(out2["changes"]["skills_added"])

        cand = db.get(Candidate, out1["candidate_id"])
        assert db.query(ResumeVersion).filter_by(candidate_id=cand.id).count() == 2
        assert cand.current_version_id == db.query(ResumeVersion).filter_by(candidate_id=cand.id, version_no=2).one().id
        assert cand.email == first["email"]  # decrypts fine
        assert db.query(Candidate).count() == 1


def test_candidate_user_upload_goes_to_own_profile(client, tmp_path):
    with SessionLocal() as db:
        user = User(email="me@example.com", password_hash="x", role=Role.candidate)
        db.add(user)
        db.commit()
        out = ingest_resume(db, _stored(TEXT_RESUMES[1]["file"], tmp_path), user, today=TODAY)
        db.refresh(user)
        assert out["outcome"] == "created" and user.candidate_id == out["candidate_id"]
        # A second (different) resume from the same user updates the same profile.
        out2 = ingest_resume(db, _stored(TEXT_RESUMES[2]["file"], tmp_path), user, today=TODAY)
        assert out2["outcome"] == "new_version" and out2["candidate_id"] == user.candidate_id


# ------------------------------------------------------------------ API + background task
def _files(*names):
    return [("files", (n, pdf(n), "application/pdf")) for n in names]


def test_upload_batch_end_to_end(client, recruiter_headers, monkeypatch):
    monkeypatch.setattr(pdf_text, "tesseract_available", lambda: False)  # same result on any machine
    names = [TEXT_RESUMES[0]["file"], TEXT_RESUMES[3]["file"], SCANNED[0]["file"],
             "bad_encrypted.pdf", "bad_not_a_pdf.pdf"]
    r = client.post("/resumes/upload", files=_files(*names), headers=recruiter_headers)
    assert r.status_code == 201, r.text
    body = r.json()
    assert len(body["accepted"]) == 3
    assert {x["filename"]: x["reason"][:20] for x in body["rejected"]} == {
        "bad_encrypted.pdf": "PDF is password-prot", "bad_not_a_pdf.pdf": "Not a PDF file (cont"}

    load_handlers()
    with SessionLocal() as db:
        task = claim_next_task(db)
    assert run_task(task) == TaskStatus.completed
    result = client.get(f"/tasks/{task.id}", headers=recruiter_headers).json()["result"]
    assert result["created"] == 2 and result["failed"] == 1
    failed = next(f for f in result["files"] if f["outcome"] == "failed")
    assert "flagged for manual review" in failed["error"]


def test_upload_only_bad_files_is_422(client, recruiter_headers):
    r = client.post("/resumes/upload", files=_files("bad_corrupt.pdf"), headers=recruiter_headers)
    assert r.status_code == 422
    assert "Corrupt PDF" in r.json()["detail"]["rejected"][0]["reason"]


def test_candidate_uploads_exactly_one_file(client, candidate_headers):
    r = client.post("/resumes/upload", files=_files(TEXT_RESUMES[0]["file"], TEXT_RESUMES[1]["file"]),
                    headers=candidate_headers)
    assert r.status_code == 400
