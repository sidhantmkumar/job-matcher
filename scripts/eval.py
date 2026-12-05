"""Offline evaluation of the three things the system has to get right:

  1. Resume parsing     - fields from the 12 sample PDFs vs samples/resumes/ground_truth.json
  2. Skill extraction   - from job ads: 20 hand-labelled hard ads (eval/job_descriptions.json)
                          and the 66 DevBoard ads (correct answers rebuilt from the generator's templates)
  3. Ranking            - 12 candidates x 66 DevBoard jobs, scored by the real score_match(),
                          vs hand relevance labels by role family (eval/relevance.json),
                          compared with a random order and a skills-overlap-only baseline

No internet, no database, no Docker: it calls the same functions the API and worker use.
Scanned resumes need Tesseract; without it they are skipped (and the report says so).

Usage (repo root):   python scripts/eval.py          (or: make eval)
Writes eval/REPORT.md (readable) and eval/results.json (numbers). Exit code 1 if a metric
drops below its minimum in MINIMUMS, so CI can catch a regression.
"""
import json
import re
import sys
from datetime import date
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))

from app.evaluation import Counts, jaccard, ndcg_at_k, precision_at_k, random_baseline  # noqa: E402
from app.jobs.enrich import enrich_job  # noqa: E402
from app.matching.scoring import score_match  # noqa: E402
from app.resumes.parser import parse_resume  # noqa: E402
from app.resumes.pdf_text import extract_text, tesseract_available  # noqa: E402
from app.resumes.validation import UploadRejected, validate_pdf_bytes  # noqa: E402
from app.schemas import JobIn  # noqa: E402
from app.skills import get_taxonomy, skill_key, split_job_skills  # noqa: E402

RESUMES = ROOT / "samples" / "resumes"
EVAL = ROOT / "eval"
DEVBOARD_JOBS = ROOT / "mock_site" / "public" / "data" / "jobs.json"
# The sample resumes were generated on this date; parsing "until Present" uses it, so the
# years of experience are the same whenever the evaluation runs.
GENERATED_ON = date(2026, 12, 1)
YEARS_TOLERANCE = 1.0  # ground truth is a whole number; real date ranges add 0-11 months
K = 10                 # NDCG@10

# Regression gate: set a little under the results when this script was written (2026-12-05).
MINIMUMS = {
    "parsing.field_accuracy": 0.95,
    "parsing.skills_recall": 0.95,
    "skills_hand.any_f1": 0.90,
    "skills_devboard.full_f1": 0.97,
    "ranking.parsed.precision_at_3": 0.90,
    "ranking.parsed.ndcg_at_10": 0.90,
}

tx = get_taxonomy()
report: list[str] = []
results: dict = {}


def out(line: str = "") -> None:
    """Print a line and keep it for eval/REPORT.md."""
    print(line)
    report.append(line)


def pct(x: float) -> str:
    return f"{100 * x:.1f}%"


def norm(skills) -> list[str]:
    """Every skill list goes through the taxonomy (unknown names are kept as written)."""
    return tx.normalize_list(list(skills or []))


# --------------------------------------------------------------------------- 1. parsing
FIELDS = ["name", "email", "phone", "city", "current_title", "years_experience", "education"]


def field_ok(field: str, got, want) -> bool:
    if field == "phone":
        return re.sub(r"\D", "", got or "") == re.sub(r"\D", "", want or "")
    if field == "years_experience":
        return got is not None and abs(got - want) <= YEARS_TOLERANCE
    if field == "education":
        key = lambda e: (str(e.get("degree", "")).casefold(), str(e.get("institution", "")).casefold(), e.get("year"))  # noqa: E731
        return sorted(map(key, got or [])) == sorted(map(key, want or []))
    return (got or "").strip().casefold() == (want or "").strip().casefold()


def evaluate_parsing() -> list[SimpleNamespace]:
    out("## 1. Resume parsing")
    out()
    truth = json.loads((RESUMES / "ground_truth.json").read_text(encoding="utf-8"))
    ocr = tesseract_available()
    by_layout: dict[str, dict] = {}
    skills_all = Counts()
    parsed_people, notes = [], []
    for person in truth:
        if person["layout"] == "scanned" and not ocr:
            notes.append(f"- Skipped `{person['file']}`: Tesseract is not installed.")
            continue
        text = extract_text(str(RESUMES / person["file"]))
        got = parse_resume(text, person["file"], today=GENERATED_ON).model_dump()
        row = by_layout.setdefault(person["layout"], {"files": 0, "ok": dict.fromkeys(FIELDS, 0), "skills": Counts()})
        row["files"] += 1
        wrong = []
        for f in FIELDS:
            if field_ok(f, got[f], person[f]):
                row["ok"][f] += 1
            else:
                wrong.append(f"{f}: got {got[f]!r}, expected {person[f]!r}")
        extra, missed = row["skills"].add(got["skills"], norm(person["skills"]))
        skills_all.add(got["skills"], norm(person["skills"]))
        if wrong or extra or missed:
            details = wrong + ([f"extra skills {sorted(extra)}"] if extra else []) + ([f"missed skills {sorted(missed)}"] if missed else [])
            notes.append(f"- `{person['file']}`: " + "; ".join(details))
        parsed_people.append(SimpleNamespace(name=person["name"], parsed=got, truth=person))

    out("Field accuracy per layout (years: within ±1 year; phone: digits only; skills: precision / recall).")
    out()
    out("| Layout | Files | " + " | ".join(FIELDS) + " | Skills P | Skills R |")
    out("|---|---|" + "---|" * len(FIELDS) + "---|---|")
    total_ok = total = 0
    for layout, row in sorted(by_layout.items()):
        n = row["files"]
        cells = [f"{row['ok'][f]}/{n}" for f in FIELDS]
        total_ok += sum(row["ok"].values())
        total += n * len(FIELDS)
        out(f"| {layout} | {n} | " + " | ".join(cells) + f" | {pct(row['skills'].precision)} | {pct(row['skills'].recall)} |")
    acc = total_ok / total if total else 0.0
    out()
    out(f"**All fields: {total_ok}/{total} correct ({pct(acc)}).** "
        f"Skills: precision {pct(skills_all.precision)}, recall {pct(skills_all.recall)} "
        f"({skills_all.tp} right, {skills_all.fp} extra, {skills_all.fn} missed).")

    # The 3 broken files must be rejected at upload, with a reason.
    rejected = []
    for bad in sorted(RESUMES.glob("bad_*.pdf")):
        try:
            validate_pdf_bytes(bad.read_bytes())
            rejected.append(f"- `{bad.name}`: **accepted (wrong)**")
        except UploadRejected as exc:
            rejected.append(f"- `{bad.name}`: rejected - {exc}")
    out()
    out("Broken files:")
    for line in rejected:
        out(line)
    out()
    out("Differences, file by file:" if notes else "No differences.")
    for line in notes:
        out(line)
    out()
    results["parsing"] = {"files": sum(r["files"] for r in by_layout.values()), "field_accuracy": acc,
                          "skills_precision": skills_all.precision, "skills_recall": skills_all.recall,
                          "broken_files_rejected": sum("rejected -" in r for r in rejected),
                          "ocr_available": ocr}
    return parsed_people


# --------------------------------------------------------------------------- 2. skills
def devboard_text(job: dict) -> str:
    """The description as the DevBoard extractor sees it: one line per paragraph, heading, list item."""
    lines = []
    for block in job["description"]:
        lines += block["items"] if block["type"] == "ul" else [block["text"]]
    return "\n".join(lines)


_REQ_ITEM = re.compile(r"^(?:Strong knowledge of|Hands-on experience with) (.+)$")
_NICE_ITEM = re.compile(r"^(?:Familiarity with (.+)|Experience with (.+) is a plus\.)$")
_YEARS_ITEM = re.compile(r"^(\d+)\+ years of professional experience$")


def devboard_truth(job: dict) -> tuple[list[str], list[str], float | None]:
    """Correct answer for a DevBoard ad, read back from the generator's fixed sentence templates
    (scripts/generate_mock_jobs.py). Benefits are never skills."""
    required, nice, years = [], [], None
    section = None
    for block in job["description"]:
        if block["type"] == "h3":
            section = block["text"]
            continue
        items = block["items"] if block["type"] == "ul" else [block["text"]]
        for item in items:
            if section == "Benefits":
                continue
            if m := _REQ_ITEM.match(item):
                required.append(m.group(1))
            elif m := _NICE_ITEM.match(item):
                nice.append(m.group(1) or m.group(2))
            elif m := _YEARS_ITEM.match(item):
                years = float(m.group(1))
    return norm(required), norm(nice), years


def score_ads(ads, predict) -> dict:
    """ads: [(id, truth_req, truth_nice, truth_years, extra)]; predict(ad) -> (req, nice, years)."""
    req, nice, any_ = Counts(), Counts(), Counts()
    years_ok, errors = 0, []
    for ad in ads:
        ad_id, t_req, t_nice, t_years = ad[:4]
        p_req, p_nice, p_years = predict(ad)
        req.add(p_req, t_req)
        nice.add(p_nice, t_nice)
        extra, missed = any_.add(set(p_req) | set(p_nice), set(t_req) | set(t_nice))
        wrong_list = sorted((set(p_req) & set(t_nice)) | (set(p_nice) & set(t_req)))
        y_ok = (p_years == t_years) or (p_years is not None and t_years is not None and abs(p_years - t_years) < 1e-9)
        years_ok += y_ok
        msg = []
        if extra:
            msg.append(f"extra {sorted(extra)}")
        if missed:
            msg.append(f"missed {sorted(missed)}")
        if wrong_list:
            msg.append(f"in the wrong list {wrong_list}")
        if not y_ok:
            msg.append(f"years {p_years} (expected {t_years})")
        if msg:
            errors.append(f"- `{ad_id}`: " + "; ".join(msg))
    return {"required": req, "nice": nice, "any": any_, "years_acc": years_ok / len(ads), "errors": errors, "n": len(ads)}


def skills_table(rows: list[tuple[str, dict]]) -> None:
    out("| Set | Ads | Any skill P / R / F1 | Required P / R | Nice-to-have P / R | Min. years exact |")
    out("|---|---|---|---|---|---|")
    for label, r in rows:
        a, q, n = r["any"], r["required"], r["nice"]
        out(f"| {label} | {r['n']} | {pct(a.precision)} / {pct(a.recall)} / {pct(a.f1)} | "
            f"{pct(q.precision)} / {pct(q.recall)} | {pct(n.precision)} / {pct(n.recall)} | {pct(r['years_acc'])} |")


def evaluate_skills() -> list[SimpleNamespace]:
    out("## 2. Skill extraction from job ads")
    out()
    # 2a. hand-labelled hard cases, through the full enrichment used for crawled jobs
    hand = json.loads((EVAL / "job_descriptions.json").read_text(encoding="utf-8"))["ads"]
    hand_ads = [(a["id"], norm(a["required"]), norm(a["nice"]), a["min_years"], a) for a in hand]

    def predict_hand(ad):
        job = enrich_job({"title": ad[4]["title"], "description": ad[4]["text"]})
        return job["required_skills"], job["nice_to_have_skills"], job["min_experience_years"]

    hand_res = score_ads(hand_ads, predict_hand)

    # 2b. DevBoard: description only (the text rules alone), and the full pipeline (+ tags + title)
    board = json.loads(DEVBOARD_JOBS.read_text(encoding="utf-8"))
    board_ads = [(f"devboard #{j['id']} {j['title']}", *devboard_truth(j), j) for j in board]

    def predict_desc(ad):
        req, nice = split_job_skills(devboard_text(ad[4]))
        return req, nice, enrich_job({"description": devboard_text(ad[4])})["min_experience_years"]

    def predict_full(ad):
        j = ad[4]
        job = enrich_job({"title": j["title"], "description": devboard_text(j), "required_skills": j["tags"]})
        return job["required_skills"], job["nice_to_have_skills"], job["min_experience_years"]

    desc_res = score_ads(board_ads, predict_desc)
    full_res = score_ads(board_ads, predict_full)

    out("P = precision, R = recall. \"Any skill\" ignores which list a skill went into; "
        "\"Required\" / \"Nice-to-have\" also check the list.")
    out()
    skills_table([("Hand-labelled hard ads (title + text)", hand_res),
                  ("DevBoard, description text only", desc_res),
                  ("DevBoard, full pipeline (tags + title + text)", full_res)])
    out()
    out("Hand-labelled ads, every difference:" if hand_res["errors"] else "Hand-labelled ads: no differences.")
    for line in hand_res["errors"]:
        out(line)
    out()
    out(f"DevBoard (full pipeline): {len(full_res['errors'])} of {full_res['n']} ads differ"
        + (":" if full_res["errors"] else "."))
    for line in full_res["errors"][:15]:
        out(line)
    if len(full_res["errors"]) > 15:
        out(f"- ... and {len(full_res['errors']) - 15} more (same patterns)")
    out()
    for key, r in (("skills_hand", hand_res), ("skills_devboard_desc", desc_res), ("skills_devboard", full_res)):
        results[key] = {"ads": r["n"], "any_precision": r["any"].precision, "any_recall": r["any"].recall,
                        "any_f1": r["any"].f1, "required_f1": r["required"].f1, "nice_f1": r["nice"].f1,
                        "min_years_accuracy": r["years_acc"]}
    results["skills_devboard"]["full_f1"] = full_res["any"].f1
    return board


# --------------------------------------------------------------------------- 3. ranking
def evaluate_ranking(people: list[SimpleNamespace], board: list[dict]) -> None:
    out("## 3. Ranking (best jobs for each candidate)")
    out()
    labels = json.loads((EVAL / "relevance.json").read_text(encoding="utf-8"))
    family_of = {title: fam for fam, titles in labels["job_families"].items() for title in titles}
    unlabelled = sorted({j["title"] for j in board} - set(family_of))
    if unlabelled:
        raise SystemExit(f"eval/relevance.json has no family for these job titles: {unlabelled}")

    # The jobs exactly as the crawler would store them: extractor fields -> enrich_job -> JobIn.
    jobs = []
    for j in board:
        raw = {"title": j["title"], "company": j["company"], "location": j["location"], "job_type": j["job_type"],
               "salary": j["salary"], "posted_date": j["posted"], "required_skills": j["tags"],
               "description": devboard_text(j), "source": "devboard"}
        jobs.append(JobIn.model_validate(enrich_job(raw)))

    def grade(person: SimpleNamespace, job_title: str) -> int:
        g = labels["candidates"][person.name].get(family_of[job_title], 0)
        # Seniority rule (see relevance.json): "Senior ..." jobs are one grade lower for juniors.
        if job_title.startswith("Senior") and person.truth["years_experience"] < labels["senior_min_years"]:
            g = max(0, g - 1)
        return g

    def grades_for(person: SimpleNamespace) -> list[int]:
        return [grade(person, job.title) for job in jobs]

    def rank(scores: list[float]) -> list[int]:
        """Job indexes, best first. Equal scores keep the file order, so runs are repeatable."""
        return sorted(range(len(scores)), key=lambda i: (-scores[i], i))

    variants = {
        "parsed": lambda p: SimpleNamespace(skills=p.parsed["skills"], years_experience=p.parsed["years_experience"],
                                            city=p.parsed["city"]),
        "truth": lambda p: SimpleNamespace(skills=norm(p.truth["skills"]), years_experience=p.truth["years_experience"],
                                           city=p.truth["city"]),
    }
    summary, per_candidate, job_top_ok, truth_misses, job_misses = {}, [], 0, [], []
    parsed_scores = {}
    for variant, make in variants.items():
        p3 = nd = jp3 = jnd = rp3 = rnd = 0.0
        for person in people:
            cand = make(person)
            grades = grades_for(person)
            scores = [score_match(cand, job).score for job in jobs]
            order = rank(scores)
            ranked = [grades[i] for i in order]
            have = {skill_key(s) for s in cand.skills}
            overlap = [jaccard(have, {skill_key(s) for s in job.required_skills + job.nice_to_have_skills}) for job in jobs]
            j_ranked = [grades[i] for i in rank(overlap)]
            r3, rn = random_baseline(grades, K)
            p3 += precision_at_k(ranked, 3)
            nd += ndcg_at_k(ranked, K)
            jp3 += precision_at_k(j_ranked, 3)
            jnd += ndcg_at_k(j_ranked, K)
            rp3 += r3
            rnd += rn
            if variant == "truth" and precision_at_k(ranked, 3) < 1:
                truth_misses.append(f"{person.name} ({', '.join(f'{jobs[i].title} {scores[i]:.1f}' for i in order[:3])})")
            if variant == "parsed":
                parsed_scores[person.name] = scores
                top3 = ", ".join(f"{jobs[i].title} ({scores[i]:.1f}, grade {grades[i]})" for i in order[:3])
                per_candidate.append(f"| {person.name} | {pct(precision_at_k(ranked, 3))} | "
                                     f"{ndcg_at_k(ranked, K):.3f} | {top3} |")
        n = len(people)
        summary[variant] = {"precision_at_3": p3 / n, "ndcg_at_10": nd / n,
                            "overlap_precision_at_3": jp3 / n, "overlap_ndcg_at_10": jnd / n,
                            "random_precision_at_3": rp3 / n, "random_ndcg_at_10": rnd / n}

    # The other direction: is the best candidate for each job someone who wants that kind of job?
    # Only jobs where at least one candidate is fully suitable (grade 2) can be judged.
    no_suitable = []
    for idx, job in enumerate(jobs):
        if not any(grade(p, job.title) == 2 for p in people):
            no_suitable.append(job.title)
            continue
        best = max(people, key=lambda p: (parsed_scores[p.name][idx], p.name))
        if grade(best, job.title) == 2:
            job_top_ok += 1
        else:
            job_misses.append(f"{job.title} -> {best.name} ({parsed_scores[best.name][idx]:.1f}, grade {grade(best, job.title)})")

    s = summary["parsed"]
    out(f"{len(people)} candidates × {len(jobs)} DevBoard jobs. Relevant = grade 2: the role family the candidate wants, "
        f"and not a \"Senior\" job for someone with under {labels['senior_min_years']} years.")
    out()
    out("| Ranking by | Precision@3 | NDCG@10 |")
    out("|---|---|---|")
    out(f"| **score_match(), parsed resumes** | **{pct(s['precision_at_3'])}** | **{s['ndcg_at_10']:.3f}** |")
    t = summary["truth"]
    out(f"| score_match(), ground-truth profiles | {pct(t['precision_at_3'])} | {t['ndcg_at_10']:.3f} |")
    out(f"| Skills overlap only (Jaccard), parsed | {pct(s['overlap_precision_at_3'])} | {s['overlap_ndcg_at_10']:.3f} |")
    out(f"| Random order (average of 500) | {pct(s['random_precision_at_3'])} | {s['random_ndcg_at_10']:.3f} |")
    out()
    if truth_misses:
        out("With ground-truth profiles, a non-relevant job reaches the top 3 for: " + "; ".join(truth_misses) + ".")
        out()
    judged = len(jobs) - len(no_suitable)
    out(f"Best candidate per job: for **{job_top_ok}/{judged}** jobs that have a fully suitable (grade 2) candidate, "
        f"that candidate is ranked first ({pct(job_top_ok / judged)})"
        + (": not for " + "; ".join(job_misses) + "." if job_misses else "."))
    if no_suitable:
        out(f"{len(no_suitable)} jobs have no fully suitable candidate in the sample "
            f"(only juniors in that role family): {', '.join(no_suitable)}.")
    out()
    out("Per candidate (parsed resumes):")
    out()
    out("| Candidate | P@3 | NDCG@10 | Top 3 jobs (score, label grade) |")
    out("|---|---|---|---|")
    for line in per_candidate:
        out(line)
    out()
    results["ranking"] = {**summary, "job_best_candidate_accuracy": job_top_ok / judged, "jobs_judged": judged,
                          "candidates": len(people), "jobs": len(jobs)}


# --------------------------------------------------------------------------- main
def check_minimums() -> list[str]:
    failures = []
    for path, minimum in MINIMUMS.items():
        value = results
        for part in path.split("."):
            value = value[part]
        if value < minimum:
            failures.append(f"{path} = {value:.3f} (minimum {minimum})")
    return failures


def main() -> int:
    out("# Evaluation report")
    out()
    out("Generated by `python scripts/eval.py` (offline). Read eval/README.md for what each number means.")
    out()
    people = evaluate_parsing()
    board = evaluate_skills()
    evaluate_ranking(people, board)
    failures = check_minimums()
    out("## Regression gate")
    out()
    out("All metrics are above their minimums." if not failures else "**Below minimum:**")
    for f in failures:
        out(f"- {f}")
    (EVAL / "REPORT.md").write_text("\n".join(report) + "\n", encoding="utf-8")
    (EVAL / "results.json").write_text(json.dumps(results, indent=2) + "\n", encoding="utf-8")
    print(f"\nWrote {EVAL / 'REPORT.md'} and {EVAL / 'results.json'}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
