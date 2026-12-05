"""Fill in what an extractor didn't provide, from the job's own text.

Extractors only need to return what the site shows. Shared logic derives the rest, so
every site gets the same skill / salary / experience handling.
"""
from app.normalize import clean_text, parse_salary
from app.skills import extract_min_experience, get_taxonomy, split_job_skills


def enrich_job(raw: dict) -> dict:
    job = dict(raw)
    description = clean_text(job.get("description") or "")

    # Salary given as one string ("$80k - $100k a year") -> numbers.
    salary_text = job.pop("salary", None) or job.pop("salary_text", None)
    if salary_text and job.get("salary_min") is None and job.get("salary_max") is None:
        parsed = parse_salary(str(salary_text))
        job["salary_min"], job["salary_max"] = parsed["min"], parsed["max"]
        job["salary_currency"] = job.get("salary_currency") or parsed["currency"]
        job["salary_period"] = job.get("salary_period") or parsed["period"]

    # Skills: if the site gave explicit tags use them, and add anything the description adds.
    required, nice = split_job_skills(description)
    tags = get_taxonomy().normalize_list(job.get("required_skills") or [])
    explicit_nice = get_taxonomy().normalize_list(job.get("nice_to_have_skills") or [])
    # The title is a strong signal: a "Senior Python Developer" requires Python even if the text doesn't say so.
    from_title = get_taxonomy().extract(job.get("title") or "")
    job["required_skills"] = _merge(_merge(tags, from_title), required)
    job["nice_to_have_skills"] = [s for s in _merge(explicit_nice, nice) if s not in job["required_skills"]]

    if job.get("min_experience_years") is None:
        job["min_experience_years"] = extract_min_experience(description)
    return job


def _merge(first: list[str], second: list[str]) -> list[str]:
    seen = {s.lower() for s in first}
    return first + [s for s in second if s.lower() not in seen]
