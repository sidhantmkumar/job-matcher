"""Search filters shared by the list endpoints and the exports, so both always agree."""
from sqlalchemy import String, Select, cast, func, or_, select

from app.models import Candidate, Job
from app.skills.normalizer import get_taxonomy


def json_list_contains(column, value: str):
    """True when a JSON list column holds `value` (case-insensitive), on SQLite AND Postgres.

    The list is stored as JSON text like ["Python", "Django"], so we look for "python" with its
    quotes: that matches the whole item, so "Java" doesn't match "JavaScript". `autoescape`
    makes % and _ in user input literal characters instead of LIKE wildcards.
    """
    return func.lower(cast(column, String)).contains(f'"{value.lower()}"', autoescape=True)


def _skill_name(skill: str) -> str:
    """"reactjs" -> "React", so a search uses the same names the data is stored with."""
    return get_taxonomy().normalize(skill) or skill.strip()


def _text_match(columns, q: str):
    q = q.strip().lower()
    return or_(*[func.lower(c).contains(q, autoescape=True) for c in columns])


def job_query(q: str | None = None, skills: list[str] | None = None, city: str | None = None,
              remote: bool | None = None, source: str | None = None) -> Select:
    query = select(Job)
    if q:
        query = query.where(_text_match([Job.title, Job.company, Job.description], q))
    for skill in skills or []:  # every skill must be there (AND), required or nice-to-have
        name = _skill_name(skill)
        query = query.where(or_(json_list_contains(Job.required_skills, name),
                                json_list_contains(Job.nice_to_have_skills, name)))
    if city:
        query = query.where(func.lower(Job.location).contains(city.strip().lower(), autoescape=True))
    if remote is not None:
        query = query.where(Job.is_remote == remote)
    if source:
        query = query.where(Job.source == source)
    return query


def candidate_query(q: str | None = None, skills: list[str] | None = None, city: str | None = None,
                    min_years: float | None = None) -> Select:
    query = select(Candidate)
    if q:
        query = query.where(_text_match([Candidate.name, Candidate.current_title, Candidate.summary], q))
    for skill in skills or []:
        query = query.where(json_list_contains(Candidate.skills, _skill_name(skill)))
    if city:
        query = query.where(func.lower(Candidate.city).contains(city.strip().lower(), autoescape=True))
    if min_years is not None:
        query = query.where(Candidate.years_experience >= min_years)
    return query
