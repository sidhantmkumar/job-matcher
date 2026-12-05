"""Scoring one candidate against one job: a pure function, no database.

    score = 70 * required fit + 15 * nice-to-have fit + 10 * experience fit + 5 * location fit

Each "fit" is a number from 0 to 1. The weights come from `ScoringWeights` and are scaled so
the maximum is always 100, even if custom weights don't add up to 100.

Rules (each one is tested in tests/test_matching.py):
* Skills are compared with `skill_key`, so "Node.js" == "nodejs" (and unknown skills still
  match when both sides wrote the same term).
* A skill the candidate doesn't list but that is IMPLIED by one they do (Django -> Python)
  counts for IMPLIED_CREDIT (0.75) and is shown as "Python (implied by Django)".
* A job with no nice-to-have list gives that weight to the required list (and the other way
  round), so a job isn't capped at 85 just because its ad has no "nice to have" section.
  A job with no skills at all gets 0 skill points: we can't show any skill fit.
* Experience: no minimum -> full points; otherwise years / minimum, capped at 1.
  Unknown candidate years count as 0.
* Location: remote job or same city -> 1; job location unknown -> 0.5; otherwise 0.
"""
import re
from dataclasses import dataclass, field

from app.resumes.parser import CITIES
from app.schemas import ScoringWeights
from app.skills.normalizer import get_taxonomy, skill_key

IMPLIED_CREDIT = 0.75        # an implied skill is likely known, but weaker evidence than listing it
UNKNOWN_LOCATION_FIT = 0.5   # job gives no location: neither a match nor a mismatch

_CITY_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, CITIES), key=len, reverse=True)) + r")\b", re.I)


@dataclass
class MatchResult:
    score: float                      # 0-100, one decimal
    matched_skills: list[str]         # required + nice matches; implied ones say "(implied by X)"
    missing_skills: list[str]         # REQUIRED skills the candidate doesn't have
    breakdown: dict = field(default_factory=dict)
    explanation: str = ""


# ---------------------------------------------------------------- parts
def skill_fit(job_skills: list[str], have: set[str], implied: dict[str, str]):
    """(fit 0-1 or None if the job lists none, matched labels, missing names).

    have    = skill keys the candidate lists
    implied = {skill key: name of the listed skill that implies it}
    """
    if not job_skills:
        return None, [], []
    credit, matched, missing = 0.0, [], []
    for skill in job_skills:
        key = skill_key(skill)
        if key in have:
            credit += 1
            matched.append(skill)
        elif key in implied:
            credit += IMPLIED_CREDIT
            matched.append(f"{skill} (implied by {implied[key]})")
        else:
            missing.append(skill)
    return credit / len(job_skills), matched, missing


def experience_fit(candidate_years: float | None, min_years: float | None) -> float:
    if not min_years:  # no requirement: everyone meets it
        return 1.0
    return min(1.0, (candidate_years or 0) / min_years)


def _cities(text: str) -> set[str]:
    """Canonical city names in a location string ("Bangalore, India" -> {"bengaluru", "bangalore"})."""
    found = {CITIES[m.group(1).lower()].lower() for m in _CITY_RE.finditer(text)}
    found.add(text.split(",")[0].strip().lower())  # unknown cities: compare the first part as written
    return found


def location_fit(candidate_city: str | None, job_location: str | None, job_remote: bool) -> tuple[float, str]:
    if job_remote:
        return 1.0, "remote job"
    if not job_location:
        return UNKNOWN_LOCATION_FIT, "job location unknown"
    if not candidate_city:
        return 0.0, "candidate city unknown"
    if _cities(candidate_city) & _cities(job_location):
        return 1.0, "same city"
    return 0.0, "different city"


# ---------------------------------------------------------------- whole score
def score_match(candidate, job, weights: ScoringWeights | None = None) -> MatchResult:
    """`candidate` and `job` are ORM objects, or anything with the same attributes."""
    weights = weights or ScoringWeights()
    cand_skills = list(candidate.skills or [])
    have = {skill_key(s) for s in cand_skills}
    implied = {skill_key(k): origin for k, origin in get_taxonomy().implied_by(cand_skills).items()}

    required = list(job.required_skills or [])
    nice = list(job.nice_to_have_skills or [])
    req_fit, req_matched, req_missing = skill_fit(required, have, implied)
    nice_fit, nice_matched, nice_missing = skill_fit(nice, have, implied)

    # Move the weight of a missing skill list to the other one (see module docstring).
    w_req, w_nice = weights.required, weights.nice_to_have
    notes = []
    if not required and nice:
        w_req, w_nice = 0.0, w_req + w_nice
        notes.append("job lists no required skills; nice-to-have skills carry the skill weight")
    elif required and not nice:
        w_req, w_nice = w_req + w_nice, 0.0
    elif not required and not nice:
        notes.append("job lists no skills, so no skill points can be given")

    years, min_years = candidate.years_experience, job.min_experience_years
    exp_fit = experience_fit(years, min_years)
    loc_fit, loc_reason = location_fit(candidate.city, job.location, bool(job.is_remote))

    parts = {  # name: (weight, fit)
        "required": (w_req, req_fit or 0.0),
        "nice_to_have": (w_nice, nice_fit or 0.0),
        "experience": (weights.experience, exp_fit),
        "location": (weights.location, loc_fit),
    }
    total_weight = weights.required + weights.nice_to_have + weights.experience + weights.location
    scale = 100 / total_weight  # always out of 100

    breakdown: dict = {}
    raw_score = 0.0
    for name, (w, fit) in parts.items():
        points = w * fit * scale
        raw_score += points
        breakdown[name] = {"points": round(points, 1), "max": round(w * scale, 1), "fit": round(fit, 3)}
    breakdown["required"].update(matched=len(req_matched), total=len(required))
    breakdown["nice_to_have"].update(matched=len(nice_matched), total=len(nice))
    breakdown["experience"].update(candidate_years=years, required_years=min_years)
    breakdown["location"].update(candidate_city=candidate.city, job_location=job.location, reason=loc_reason)
    breakdown["missing_nice_to_have"] = nice_missing
    breakdown["notes"] = notes

    score = round(min(100.0, raw_score), 1)
    result = MatchResult(score, req_matched + nice_matched, req_missing, breakdown)
    result.explanation = explain(result, req_matched, nice_matched)
    return result


def explain(result: MatchResult, req_matched: list[str], nice_matched: list[str]) -> str:
    """One readable paragraph built only from the breakdown, so it can never disagree with the score."""
    b = result.breakdown
    sentences = []
    req, nice = b["required"], b["nice_to_have"]
    if req["total"]:
        text = f"Has {req['matched']} of {req['total']} required skills"
        if req_matched:
            text += f" ({', '.join(req_matched)})"
        if result.missing_skills:
            text += f"; missing {', '.join(result.missing_skills)}"
        sentences.append(text + ".")
    if nice["total"]:
        text = f"Has {nice['matched']} of {nice['total']} nice-to-have skills"
        sentences.append(text + (f" ({', '.join(nice_matched)})." if nice_matched else "."))
    exp = b["experience"]
    if exp["required_years"]:
        have = "unknown" if exp["candidate_years"] is None else f"{exp['candidate_years']:g}"
        sentences.append(f"Experience: {have} years vs {exp['required_years']:g} required.")
    else:
        sentences.append("No minimum experience stated.")
    loc = b["location"]
    sentences.append(f"Location: {loc['reason']}.")
    sentences += [n[0].upper() + n[1:] + "." for n in b["notes"]]
    return f"Score {result.score:g}/100. " + " ".join(sentences)
