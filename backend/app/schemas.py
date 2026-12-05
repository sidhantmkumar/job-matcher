"""Pydantic schemas: validation + normalisation for every record that enters or leaves the system."""
from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator, model_validator

from app.models import Role, TaskStatus, TaskType
from app.normalize import clean_text, dedupe_keep_order, is_absolute_http_url, normalize_url, parse_date
from app.skills.normalizer import get_taxonomy

REMOTE_WORDS = ("remote", "anywhere", "work from home", "wfh")


# ---------------------------------------------------------------- jobs
class JobIn(BaseModel):
    """What an extractor produces. Validators turn loosely-scraped values into clean ones."""

    title: str = Field(min_length=1, max_length=300)
    company: str = Field(min_length=1, max_length=300)
    location: str | None = None
    is_remote: bool = False
    job_type: str | None = None
    salary_min: float | None = Field(default=None, ge=0)
    salary_max: float | None = Field(default=None, ge=0)
    salary_currency: str | None = None
    salary_period: Literal["year", "month", "hour"] | None = None
    posted_date: date | None = None
    description: str = ""
    required_skills: list[str] = []
    nice_to_have_skills: list[str] = []
    min_experience_years: float | None = Field(default=None, ge=0, le=50)
    apply_url: str | None = None
    source: str = Field(min_length=1)
    source_url: str | None = None

    @field_validator("title", "company", mode="before")
    @classmethod
    def _strip(cls, v):
        return clean_text(v) if isinstance(v, str) else v

    @field_validator("location", "job_type", mode="before")
    @classmethod
    def _strip_optional(cls, v):
        if v is None:
            return None
        v = clean_text(str(v))
        return v or None

    @field_validator("description", mode="before")
    @classmethod
    def _clean_description(cls, v):
        return clean_text(v)

    @field_validator("posted_date", mode="before")
    @classmethod
    def _parse_date(cls, v):
        return parse_date(v)

    @field_validator("apply_url", "source_url")
    @classmethod
    def _absolute_url(cls, v):
        if v is None:
            return None
        if not is_absolute_http_url(v):
            raise ValueError("URL must be absolute http(s)")
        return normalize_url(v)

    @field_validator("required_skills", "nice_to_have_skills", mode="before")
    @classmethod
    def _normalise_skills(cls, v):
        return get_taxonomy().normalize_list(dedupe_keep_order(v))

    @model_validator(mode="after")
    def _consistency(self):
        if self.salary_min and self.salary_max and self.salary_min > self.salary_max:
            self.salary_min, self.salary_max = self.salary_max, self.salary_min
        if self.location and any(w in self.location.lower() for w in REMOTE_WORDS):
            self.is_remote = True
        # A skill is either required or nice-to-have, never both.
        required = {s.lower() for s in self.required_skills}
        self.nice_to_have_skills = [s for s in self.nice_to_have_skills if s.lower() not in required]
        return self


class JobSummary(BaseModel):
    """A job inside lists and match results (no description: keeps responses small)."""

    model_config = ConfigDict(from_attributes=True)

    job_id: str = Field(validation_alias="id")
    title: str
    company: str
    location: str | None
    is_remote: bool
    salary_min: float | None
    salary_max: float | None
    salary_currency: str | None
    salary_period: str | None
    posted_date: date | None
    required_skills: list[str]
    nice_to_have_skills: list[str]
    min_experience_years: float | None
    source: str
    apply_url: str | None


class JobOut(JobSummary):
    """Full job detail. A plain OUTPUT model: it doesn't inherit JobIn's input validators, so
    showing a stored job never re-cleans it, and a bad stored value can't turn into a 500."""

    job_type: str | None
    description: str
    source_url: str | None
    created_at: datetime


class JobPage(BaseModel):
    total: int
    items: list[JobSummary]


# ---------------------------------------------------------------- candidates
class EducationEntry(BaseModel):
    degree: str | None = None
    institution: str | None = None
    year: int | None = Field(default=None, ge=1950, le=2100)


class CandidateParsed(BaseModel):
    """Output of the resume parser for one PDF."""

    name: str | None = None
    email: EmailStr | None = None
    phone: str | None = None
    city: str | None = None
    current_title: str | None = None
    skills: list[str] = []
    years_experience: float | None = Field(default=None, ge=0, le=60)
    education: list[EducationEntry] = []
    summary: str | None = None
    source_file: str
    parsed_with_ocr: bool = False
    warnings: list[str] = []

    @field_validator("skills", mode="before")
    @classmethod
    def _normalise_skills(cls, v):
        return get_taxonomy().normalize_list(dedupe_keep_order(v))

    @field_validator("summary", mode="before")
    @classmethod
    def _clean(cls, v):
        return clean_text(v) or None if v else None

    @field_validator("email", mode="before")
    @classmethod
    def _lower_email(cls, v):
        return v.strip().lower() if isinstance(v, str) and v.strip() else None


class CandidateOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    candidate_id: str = Field(validation_alias="id")
    name: str | None
    email: str | None  # masked unless the caller may see contact details
    phone: str | None
    city: str | None
    current_title: str | None
    skills: list[str]
    years_experience: float | None
    education: list[EducationEntry]
    summary: str | None
    source_file: str | None
    parsed_with_ocr: bool
    updated_at: datetime


class CandidateSummary(BaseModel):
    """A candidate inside lists and match results. No contact details at all: lists don't need them."""

    model_config = ConfigDict(from_attributes=True)

    candidate_id: str = Field(validation_alias="id")
    name: str | None
    city: str | None
    current_title: str | None
    skills: list[str]
    years_experience: float | None
    parsed_with_ocr: bool
    updated_at: datetime


class CandidatePage(BaseModel):
    total: int
    items: list[CandidateSummary]


class ResumeVersionOut(BaseModel):
    id: str
    version_no: int
    original_filename: str
    parsed_with_ocr: bool
    uploaded_at: datetime
    is_current: bool = False
    file_retained: bool  # False once the retention purge deleted the raw PDF (parsed data is kept)
    skills: list[str] = []
    years_experience: float | None = None
    current_title: str | None = None


# ---------------------------------------------------------------- matches
class MatchOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    candidate_id: str
    job_id: str
    score: float = Field(ge=0, le=100)
    previous_score: float | None = None
    matched_skills: list[str]
    missing_skills: list[str]
    breakdown: dict
    explanation: str


class JobMatch(MatchOut):
    """One row of 'best jobs for a candidate'."""

    rank: int
    job: JobSummary


class CandidateMatch(MatchOut):
    """One row of 'best candidates for a job'."""

    rank: int
    candidate: CandidateSummary


class JobMatchList(BaseModel):
    custom_weights: bool  # True = scored on the fly with the given weights (not stored, no previous_score)
    weights: "ScoringWeights"
    items: list[JobMatch]


class CandidateMatchList(BaseModel):
    custom_weights: bool
    weights: "ScoringWeights"
    items: list[CandidateMatch]


class ScoringWeights(BaseModel):
    required: float = Field(default=70, ge=0)
    nice_to_have: float = Field(default=15, ge=0)
    experience: float = Field(default=10, ge=0)
    location: float = Field(default=5, ge=0)

    @model_validator(mode="after")
    def _non_zero(self):
        if self.required + self.nice_to_have + self.experience + self.location <= 0:
            raise ValueError("At least one weight must be positive")
        return self


JobMatchList.model_rebuild()        # they refer to ScoringWeights, defined just above
CandidateMatchList.model_rebuild()


class MatchParams(BaseModel):
    """What to re-score. None = all. Stored scores always use the default weights;
    custom weights are applied on the fly when reading (step 8), so stored history stays comparable."""

    candidate_ids: list[str] | None = None
    job_ids: list[str] | None = None
    reason: str | None = Field(default=None, max_length=200)


# ---------------------------------------------------------------- tasks
class CrawlParams(BaseModel):
    seed_url: str
    extractor: str | None = None  # auto-detected from the seed domain if omitted
    max_depth: int = Field(default=2, ge=0, le=10)
    max_pages: int = Field(default=50, ge=1, le=5000)
    allowed_domains: list[str] = []  # defaults to the seed's domain
    use_browser: bool | None = None  # None = let the extractor decide

    @field_validator("seed_url")
    @classmethod
    def _absolute(cls, v):
        if not is_absolute_http_url(v):
            raise ValueError("seed_url must be an absolute http(s) URL")
        return normalize_url(v)

    @model_validator(mode="after")
    def _domains_allowed(self):
        from app.crawler.domains import allowed_by, globally_allowed, host_of

        seed_host = host_of(self.seed_url)
        self.allowed_domains = [d.strip().lower() for d in self.allowed_domains if d.strip()] or [seed_host]
        if not allowed_by(seed_host, self.allowed_domains):
            raise ValueError(f"seed_url host '{seed_host}' is not in allowed_domains")
        blocked = [d for d in self.allowed_domains if d == "*" or not globally_allowed(d)]
        if blocked:
            raise ValueError(
                f"Domain(s) {blocked} are not on the server allow-list (CRAWLER_ALLOWED_DOMAINS)"
            )
        return self


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    type: TaskType
    status: TaskStatus
    params: dict
    progress_done: int
    progress_total: int | None
    result: dict
    error: str | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


class TaskPage(BaseModel):
    total: int
    items: list[TaskOut]


class TaskLogOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    at: datetime
    level: str
    message: str


# ---------------------------------------------------------------- auth
class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    email: str
    role: Role
    candidate_id: str | None = None


class RegisterIn(BaseModel):
    """Self sign-up. Always creates a *candidate* account; staff accounts are created by an admin."""

    email: EmailStr
    password: str = Field(min_length=8, max_length=128)


class UserCreate(RegisterIn):
    role: Role


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut
