"""Matching: the pure scoring rules, storing scores, top-10 queries and the 'match' task."""
from types import SimpleNamespace

import pytest

from app.db import SessionLocal
from app.matching.engine import rescore, top_candidates_for_job, top_jobs_for_candidate
from app.matching.scoring import IMPLIED_CREDIT, location_fit, score_match
from app.models import Candidate, Job, Match, Task, TaskStatus, TaskType
from app.schemas import ScoringWeights
from app.tasks.registry import load_handlers
from app.tasks.service import claim_next_task, run_task


def cand(skills=(), years=None, city=None):
    return SimpleNamespace(skills=list(skills), years_experience=years, city=city)


def job(required=(), nice=(), min_years=None, location=None, remote=False):
    return SimpleNamespace(required_skills=list(required), nice_to_have_skills=list(nice),
                           min_experience_years=min_years, location=location, is_remote=remote)


# ---------------------------------------------------------------- pure scoring
def test_perfect_match_is_100():
    r = score_match(cand(["Python", "Docker", "AWS"], 5, "Pune"),
                    job(["Python", "Docker"], ["AWS"], 3, "Pune, India"))
    assert r.score == 100
    assert r.missing_skills == []
    assert r.matched_skills == ["Python", "Docker", "AWS"]


def test_no_overlap_gets_only_experience_and_location():
    r = score_match(cand(["Excel"], 5, "Pune"), job(["Python", "Docker"], ["AWS"], 3, "Pune"))
    assert r.score == 15  # 10 experience + 5 location
    assert r.missing_skills == ["Python", "Docker"]
    assert r.breakdown["missing_nice_to_have"] == ["AWS"]


def test_required_fraction():
    r = score_match(cand(["Python"], 5, "Pune"), job(["Python", "Docker"], ["AWS"], 3, "Pune"))
    assert r.breakdown["required"]["points"] == 35  # 1 of 2 -> half of 70
    assert r.score == 50


def test_implied_skill_counts_at_reduced_credit_and_is_labelled():
    r = score_match(cand(["Django"]), job(["Python"]))
    assert "Python (implied by Django)" in r.matched_skills
    assert r.missing_skills == []
    assert r.breakdown["required"]["fit"] == IMPLIED_CREDIT


def test_implied_chain_names_the_listed_skill():
    r = score_match(cand(["Django REST Framework"]), job(["Python", "Django"]))
    assert r.matched_skills == ["Python (implied by Django REST Framework)",
                                "Django (implied by Django REST Framework)"]


def test_listed_skill_beats_implied():
    r = score_match(cand(["Django", "Python"]), job(["Python"]))
    assert r.matched_skills == ["Python"]
    assert r.breakdown["required"]["fit"] == 1


def test_implication_only_goes_one_way():
    r = score_match(cand(["Python"]), job(["Django"]))  # knowing Python doesn't mean knowing Django
    assert r.missing_skills == ["Django"]


def test_bi_tool_implies_data_analysis_but_excel_does_not():
    r = score_match(cand(["SQL", "Power BI"]), job(["SQL", "Data Analysis"]))
    assert "Data Analysis (implied by Power BI)" in r.matched_skills
    assert score_match(cand(["SQL", "Excel"]), job(["Data Analysis"])).missing_skills == ["Data Analysis"]


def test_unknown_skills_match_case_and_punctuation_insensitively():
    r = score_match(cand(["Basket-Weaving"]), job(["basket weaving"]))
    assert r.missing_skills == []


def test_no_nice_list_moves_weight_to_required():
    r = score_match(cand(["Python"], 5, "Pune"), job(["Python"], [], 3, "Pune"))
    assert r.score == 100
    assert r.breakdown["required"]["max"] == 85
    assert r.breakdown["nice_to_have"]["max"] == 0


def test_no_required_list_moves_weight_to_nice():
    r = score_match(cand(["AWS"], 5, "Pune"), job([], ["AWS", "Docker"], 3, "Pune"))
    assert r.breakdown["nice_to_have"]["max"] == 85
    assert r.score == pytest.approx(57.5)  # half of 85 + 10 + 5
    assert "no required skills" in r.explanation


def test_job_without_any_skills_gets_no_skill_points():
    r = score_match(cand(["Python"], 5, "Pune"), job([], [], 3, "Pune"))
    assert r.score == 15
    assert "no skills" in r.explanation


def test_experience_scales_down_and_unknown_counts_as_zero():
    j = job(["Python"], [], 4)
    assert score_match(cand(["Python"], 2), j).breakdown["experience"]["points"] == 5
    assert score_match(cand(["Python"], 8), j).breakdown["experience"]["points"] == 10  # capped
    unknown = score_match(cand(["Python"], None), j)
    assert unknown.breakdown["experience"]["points"] == 0
    assert "unknown years vs 4 required" in unknown.explanation
    assert score_match(cand(["Python"], None), job(["Python"])).breakdown["experience"]["fit"] == 1


@pytest.mark.parametrize("city, location, remote, fit", [
    ("Pune", "Remote", True, 1.0),
    ("Bangalore", "Bengaluru, Karnataka", False, 1.0),     # spelling variant
    ("Pune", "Hybrid - Pune office", False, 1.0),
    ("Pune", "Mumbai, India", False, 0.0),
    ("Pune", None, False, 0.5),                            # job location unknown
    (None, "Mumbai", False, 0.0),                          # candidate city unknown
    ("Stewartbury", "Stewartbury, AA", False, 1.0),        # city not in our list: compared as written
])
def test_location_fit(city, location, remote, fit):
    assert location_fit(city, location, remote)[0] == fit


def test_custom_weights_are_scaled_to_100():
    w = ScoringWeights(required=1, nice_to_have=0, experience=1, location=0)
    r = score_match(cand(["Python"], 0), job(["Python"], [], 3), w)
    assert r.score == 50  # required full (50), experience 0


def test_breakdown_points_add_up_to_score():
    r = score_match(cand(["Django", "Docker"], 2.5, "Pune"),
                    job(["Python", "Docker", "Kubernetes"], ["AWS", "Redis"], 4, "Mumbai"))
    parts = sum(r.breakdown[p]["points"] for p in ("required", "nice_to_have", "experience", "location"))
    assert abs(parts - r.score) <= 0.2  # each part is rounded to one decimal
    assert r.explanation.startswith(f"Score {r.score:g}/100.")
    assert "missing Kubernetes" in r.explanation


# ---------------------------------------------------------------- stored matches
def _seed(db):
    jobs = [
        Job(fingerprint="f1", title="Python Dev", company="A", source="t", location="Pune",
            required_skills=["Python", "Django"], nice_to_have_skills=["Docker"], min_experience_years=2),
        Job(fingerprint="f2", title="Frontend Dev", company="B", source="t", is_remote=True,
            required_skills=["React", "TypeScript"], nice_to_have_skills=[]),
        Job(fingerprint="f3", title="Data Analyst", company="C", source="t", location="Mumbai",
            required_skills=["SQL", "Excel"], nice_to_have_skills=["Python"]),
    ]
    cands = [
        Candidate(name="Py Person", skills=["Python", "Django", "Docker"], years_experience=3, city="Pune"),
        Candidate(name="FE Person", skills=["React", "TypeScript"], years_experience=1, city="Delhi"),
    ]
    db.add_all(jobs + cands)
    db.commit()
    return jobs, cands


def test_rescore_all_stores_every_pair_and_ranks():
    with SessionLocal() as db:
        jobs, cands = _seed(db)
        result = rescore(db)
        assert result["pairs"] == 6 and result["created"] == 6
        assert db.query(Match).count() == 6

        top = top_jobs_for_candidate(db, cands[0].id)
        assert [m.job_id for m in top][0] == jobs[0].id
        assert top[0].score == 100
        assert [m.score for m in top] == sorted((m.score for m in top), reverse=True)

        best_for_frontend = top_candidates_for_job(db, jobs[1].id)
        assert best_for_frontend[0].candidate_id == cands[1].id
        assert len(top_jobs_for_candidate(db, cands[0].id, limit=2)) == 2


def test_rescore_after_resume_change_keeps_previous_score():
    with SessionLocal() as db:
        jobs, cands = _seed(db)
        rescore(db)
        fe = cands[1]
        before = db.query(Match).filter_by(candidate_id=fe.id, job_id=jobs[0].id).one().score

        fe.skills = ["React", "TypeScript", "Python", "Django"]  # a new resume version
        db.commit()
        result = rescore(db, candidate_ids=[fe.id])
        assert result["candidates"] == 1 and result["pairs"] == 3
        m = db.query(Match).filter_by(candidate_id=fe.id, job_id=jobs[0].id).one()
        assert m.previous_score == before and m.score > before
        assert result["biggest_changes"][0]["job_id"] == jobs[0].id

        # An unrelated re-score with no change must not wipe out the "before -> after" delta.
        rescore(db, job_ids=[jobs[0].id])
        db.refresh(m)
        assert m.previous_score == before


def test_rescore_only_touches_given_jobs():
    with SessionLocal() as db:
        jobs, _ = _seed(db)
        result = rescore(db, job_ids=[jobs[2].id])
        assert result["pairs"] == 2
        assert {m.job_id for m in db.query(Match)} == {jobs[2].id}


# ---------------------------------------------------------------- task + API
def test_match_task_runs_and_api_requires_staff(client, recruiter_headers, candidate_headers):
    with SessionLocal() as db:
        _seed(db)
    assert client.post("/tasks/match", headers=candidate_headers).status_code == 403
    r = client.post("/tasks/match", headers=recruiter_headers)
    assert r.status_code == 201 and r.json()["type"] == "match"

    load_handlers()
    with SessionLocal() as db:
        task = claim_next_task(db)
    assert run_task(task) == TaskStatus.completed
    result = client.get(f"/tasks/{task.id}", headers=recruiter_headers).json()["result"]
    assert result["pairs"] == 6 and result["created"] == 6


def test_resume_task_queues_a_match_for_changed_candidates(monkeypatch):
    import app.resumes.task as resume_task

    def fake_ingest(db, file, uploader):
        if file["original_filename"] == "dup.pdf":
            return {"outcome": "duplicate", "candidate_id": "c-dup", "version_no": 1, "warnings": []}
        return {"outcome": "created", "candidate_id": "c-new", "version_no": 1, "warnings": []}

    monkeypatch.setattr(resume_task, "ingest_resume", fake_ingest)
    load_handlers()
    with SessionLocal() as db:
        from app.tasks.service import create_task
        create_task(db, TaskType.resume, {"files": [{"original_filename": "a.pdf"},
                                                     {"original_filename": "dup.pdf"}]}, None)
        task = claim_next_task(db)
    assert run_task(task) == TaskStatus.completed
    with SessionLocal() as db:
        match_task = db.query(Task).filter_by(type=TaskType.match).one()
        assert match_task.params["candidate_ids"] == ["c-new"]  # the duplicate isn't re-scored
        assert db.get(Task, task.id).result["match_task_id"] == match_task.id
