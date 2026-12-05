"""Resume text -> structured candidate fields (rule-based, explainable).

Steps:
1. split the text into sections by their headings (SKILLS, EXPERIENCE, EDUCATION...).
   Lines before the first heading - and lines at the top of a new column - form the "header".
2. pull each field from the section where it lives, with fallbacks:
   name        biggest font on page 1 (name_hint), else first name-like header line
   email/phone regexes over the whole text
   city        "Location:" label, else a known city in the header / contact lines
   title       headline under the name, else the first role in EXPERIENCE
   skills      SKILLS section items (normalised, unknown kept) + known skills in summary/experience
   years       date ranges in EXPERIENCE merged (overlaps counted once), else "N+ years"
   education   degree / institution / year lines in EDUCATION
   summary     SUMMARY / PROFILE section
"""
import re
from datetime import date

from app.resumes.pdf_text import COLUMN_BREAK, TextResult
from app.schemas import CandidateParsed
from app.skills import get_taxonomy

# --------------------------------------------------------------------------- sections
SECTION_ALIASES = {
    "summary": ["summary", "professional summary", "profile", "professional profile", "about", "about me",
                "objective", "career objective", "overview"],
    "skills": ["skills", "technical skills", "key skills", "core skills", "core competencies", "competencies",
               "tech stack", "technologies", "skills & tools", "skills and tools", "tools"],
    "experience": ["experience", "work experience", "professional experience", "employment",
                   "employment history", "work history", "career history"],
    "education": ["education", "academics", "academic background", "qualifications", "education & training"],
    "contact": ["contact", "contact info", "contact information", "contact details", "personal details", "personal info"],
    "projects": ["projects", "personal projects", "key projects"],
    "certifications": ["certifications", "certificates", "courses", "licenses & certifications"],
    "languages": ["languages", "spoken languages"],
    "other": ["interests", "hobbies", "awards", "achievements", "publications", "references", "volunteering"],
}
_HEADING_LOOKUP = {alias: section for section, aliases in SECTION_ALIASES.items() for alias in aliases}


def _heading_of(line: str) -> str | None:
    key = re.sub(r"[^a-z& ]", "", line.lower()).strip()
    key = re.sub(r"\s+", " ", key)
    if len(line) > 40 or not key:
        return None
    return _HEADING_LOOKUP.get(key)


def split_sections(text: str) -> dict[str, list[str]]:
    sections: dict[str, list[str]] = {"header": []}
    current = "header"
    for raw in text.splitlines():
        line = raw.strip()
        if not line:
            continue
        if line == COLUMN_BREAK:
            current = "header"  # top of a new column: name/title often live here (two-column layouts)
            continue
        heading = _heading_of(line)
        if heading:
            current = heading
            sections.setdefault(current, [])
            continue
        sections.setdefault(current, []).append(line)
    return sections


# --------------------------------------------------------------------------- contact
EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
PHONE_RE = re.compile(r"(?<![\w/])(\+?\d[\d\s().-]{8,}\d)(?![\w/])")
URL_RE = re.compile(r"(https?://|www\.|linkedin\.com|github\.com)", re.I)

CITIES = {
    "bengaluru": "Bengaluru", "bangalore": "Bengaluru", "pune": "Pune", "hyderabad": "Hyderabad",
    "mumbai": "Mumbai", "bombay": "Mumbai", "delhi": "Delhi", "new delhi": "Delhi", "gurgaon": "Gurugram",
    "gurugram": "Gurugram", "noida": "Noida", "chennai": "Chennai", "kolkata": "Kolkata", "ahmedabad": "Ahmedabad",
    "jaipur": "Jaipur", "kochi": "Kochi", "chandigarh": "Chandigarh", "indore": "Indore",
    "london": "London", "manchester": "Manchester", "berlin": "Berlin", "munich": "Munich", "paris": "Paris",
    "amsterdam": "Amsterdam", "dublin": "Dublin", "new york": "New York", "san francisco": "San Francisco",
    "seattle": "Seattle", "austin": "Austin", "boston": "Boston", "chicago": "Chicago", "toronto": "Toronto",
    "vancouver": "Vancouver", "singapore": "Singapore", "dubai": "Dubai", "sydney": "Sydney",
    "melbourne": "Melbourne", "remote": "Remote",
}
_CITY_RE = re.compile(r"\b(" + "|".join(sorted(map(re.escape, CITIES), key=len, reverse=True)) + r")\b", re.I)
_LOCATION_LABEL_RE = re.compile(r"^(?:location|address|city|based in|lives in)\s*[:\-]\s*(.+)$", re.I)


def find_email(text: str) -> str | None:
    """First syntactically valid email (checked with the same validator the schema uses)."""
    from email_validator import EmailNotValidError, validate_email

    for m in EMAIL_RE.finditer(text):
        try:
            return validate_email(m.group(0), check_deliverability=False).normalized.lower()
        except EmailNotValidError:
            continue
    return None


def find_phone(text: str) -> str | None:
    for m in PHONE_RE.finditer(text):
        candidate = m.group(1).strip()
        digits = re.sub(r"\D", "", candidate)
        if 10 <= len(digits) <= 15 and not re.fullmatch(r"(19|20)\d{2}\s*[-–]\s*(19|20)\d{2}", candidate):
            return re.sub(r"\s+", " ", candidate)
    return None


def find_city(lines: list[str]) -> str | None:
    for line in lines:
        m = _LOCATION_LABEL_RE.match(line)
        if m:
            value = m.group(1)
            known = _CITY_RE.search(value)
            return CITIES[known.group(1).lower()] if known else value.split(",")[0].strip()[:100]
    for line in lines:
        for part in re.split(r"[|•·]", line):
            if EMAIL_RE.search(part):
                continue
            known = _CITY_RE.search(part)
            if known:
                return CITIES[known.group(1).lower()]
    return None


# --------------------------------------------------------------------------- name & title
ROLE_RE = re.compile(
    r"\b(engineer|developer|analyst|scientist|manager|designer|architect|consultant|administrator|"
    r"specialist|intern|lead|programmer|tester|sdet|devops|officer|associate|director|head of|researcher)\b",
    re.I,
)
_NAME_TOKEN_RE = re.compile(r"^[A-Z][a-zA-Z'’.-]+$")


def looks_like_name(line: str) -> bool:
    if not line or EMAIL_RE.search(line) or URL_RE.search(line) or any(ch.isdigit() for ch in line):
        return False
    if _heading_of(line) or ROLE_RE.search(line) or "|" in line:
        return False
    tokens = line.replace(",", " ").split()
    return 2 <= len(tokens) <= 4 and all(_NAME_TOKEN_RE.match(t) or t.isupper() for t in tokens)


def find_name(header: list[str], hint: str | None) -> str | None:
    if hint and looks_like_name(hint):
        return " ".join(hint.split())
    for line in header[:8]:
        if looks_like_name(line):
            return line.title() if line.isupper() else line
    return None


def _role_from_experience_line(line: str) -> str | None:
    if not ROLE_RE.search(line):
        return None
    title = re.split(r"\s+[-–—|@]\s+|\s+at\s+|,\s+", line, maxsplit=1)[0]
    title = re.sub(DATE_RANGE_RE, "", title).strip(" -–|•")
    return title[:120] if title and len(title.split()) <= 8 else None


def find_title(header: list[str], name: str | None, experience: list[str]) -> str | None:
    """Headline under the name; else the most recent role in EXPERIENCE."""
    if name and name in header:
        after = header[header.index(name) + 1: header.index(name) + 3]
    else:
        after = header[:4]
    for line in after:
        if ROLE_RE.search(line) and not EMAIL_RE.search(line) and len(line) <= 80 and "|" not in line:
            return line.strip()
    for line in experience[:6]:
        role = _role_from_experience_line(line)
        if role:
            return role
    return None


# --------------------------------------------------------------------------- experience years
_MONTHS = {m: i for i, m in enumerate(
    ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"], start=1)}
_DATE = r"(?:(?:jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?\s+\d{4}|\d{1,2}/\d{4}|\d{4})"
_END = rf"(?:{_DATE}|present|current|now|till date|today|ongoing)"
DATE_RANGE_RE = re.compile(rf"({_DATE})\s*(?:-|–|—|to)\s*({_END})", re.I)
_YEARS_STATED_RE = re.compile(r"(\d{1,2}(?:\.\d)?)\s*\+?\s*(?:years?|yrs?)\s+(?:of\s+)?(?:professional\s+|work\s+|industry\s+)?experience", re.I)


def _parse_point(text: str, today: date, is_end: bool) -> date | None:
    t = text.strip().lower()
    if t in ("present", "current", "now", "till date", "today", "ongoing"):
        return today
    m = re.match(r"([a-z]+)\.?\s+(\d{4})", t)
    if m and m.group(1)[:3] in _MONTHS:
        return date(int(m.group(2)), _MONTHS[m.group(1)[:3]], 1)
    m = re.match(r"(\d{1,2})/(\d{4})", t)
    if m and 1 <= int(m.group(1)) <= 12:
        return date(int(m.group(2)), int(m.group(1)), 1)
    m = re.match(r"(\d{4})$", t)
    if m:
        # A bare year: count from January for a start, to December for an end... except the
        # current year, which can't extend past today.
        year = int(m.group(1))
        return min(date(year, 12, 1), today) if is_end else date(year, 1, 1)
    return None


def years_from_ranges(lines: list[str], today: date | None = None) -> float | None:
    """Sum of employment periods; overlapping periods (two part-time jobs) counted once."""
    today = today or date.today()
    spans = []
    for line in lines:
        for m in DATE_RANGE_RE.finditer(line):
            start, end = _parse_point(m.group(1), today, False), _parse_point(m.group(2), today, True)
            if start and end and start <= end and 1950 < start.year <= today.year:
                spans.append((start, end))
    if not spans:
        return None
    spans.sort()
    months, cur_start, cur_end = 0, *spans[0]
    for start, end in spans[1:]:
        if start <= cur_end:
            cur_end = max(cur_end, end)
        else:
            months += _months_between(cur_start, cur_end)
            cur_start, cur_end = start, end
    months += _months_between(cur_start, cur_end)
    return round(months / 12, 1)


def _months_between(a: date, b: date) -> int:
    return (b.year - a.year) * 12 + (b.month - a.month)


_NO_EXPERIENCE_RE = re.compile(
    r"\b(recent graduate|fresh graduate|fresher|entry[- ]level|no (?:prior |professional )?experience|"
    r"final[- ]year student|graduating in)\b", re.I)


def find_years(sections: dict[str, list[str]], text: str, today: date | None = None) -> float | None:
    """Dated jobs first; then a stated "N years of experience"; then 0 for self-described
    graduates/freshers. None means genuinely unknown."""
    from_ranges = years_from_ranges(sections.get("experience", []), today)
    if from_ranges is not None:
        return from_ranges
    m = _YEARS_STATED_RE.search(text)
    if m:
        return float(m.group(1))
    return 0.0 if _NO_EXPERIENCE_RE.search(text) else None


# --------------------------------------------------------------------------- skills
_SKILL_SPLIT_RE = re.compile(r"[,;|•·●▪\t]|\s{2,}|\s+-\s+")
_SKILL_LABELS = {"skills", "skill", "category", "core", "tools", "languages", "frameworks", "technical",
                 "technical skills", "other", "others", "soft skills", "databases", "cloud", "platforms",
                 "libraries", "programming", "technologies", "expertise", "proficient", "familiar"}


def find_skills(sections: dict[str, list[str]]) -> list[str]:
    taxonomy = get_taxonomy()
    items: list[str] = []
    for line in sections.get("skills", []):
        line = re.sub(r"^[A-Za-z /&]{2,30}:\s*", "", line)  # "Languages: Python, Go" -> "Python, Go"
        for part in _SKILL_SPLIT_RE.split(line):
            part = part.strip(" .")
            if part and part.lower() not in _SKILL_LABELS and len(part) <= 40:
                items.append(part)
    listed = taxonomy.normalize_list(items)
    # Skills mentioned in prose (summary / experience bullets) - known skills only.
    prose = "\n".join(sections.get("summary", []) + sections.get("experience", []) + sections.get("projects", []))
    seen = {s.lower() for s in listed}
    return listed + [s for s in taxonomy.extract(prose) if s.lower() not in seen]


# --------------------------------------------------------------------------- education
DEGREE_RE = re.compile(
    r"\b(B\.?\s?Tech|M\.?\s?Tech|B\.?E\b\.?|M\.?E\b\.?|B\.?Sc|M\.?Sc|BCA|MCA|MBA|B\.?Com|M\.?Com|Ph\.?D|"
    r"Bachelor(?:'s)?|Master(?:'s)?|Diploma|B\.?A\b\.?|M\.?A\b\.?|B\.?S\b\.?|M\.?S\b\.?|Associate)", re.I)
INSTITUTION_RE = re.compile(r"\b(University|Institute|College|School|Academy|IIT|NIT|IIIT|BITS|Polytechnic)\b", re.I)
_YEAR_RE = re.compile(r"\b(19[5-9]\d|20\d{2})\b")


def find_education(lines: list[str]) -> list[dict]:
    entries: list[dict] = []
    current: dict | None = None
    for line in lines:
        degree = DEGREE_RE.search(line)
        if degree and (current is None or current.get("degree")):
            current = {"degree": None, "institution": None, "year": None}
            entries.append(current)
        if current is None:
            current = {"degree": None, "institution": None, "year": None}
            entries.append(current)
        text = _YEAR_RE.sub("", line).strip(" ,-–|()")
        if degree and not current["degree"]:
            # "B.Tech in CS, IIT Bombay" / "MSc | University of X": the degree is the part with
            # the degree word, the institution is a later part with an institution word.
            parts = [p.strip() for p in re.split(r"\s*[,|–]\s*|\s+-\s+", text) if p.strip()]
            degree_idx = next(i for i, p in enumerate(parts) if DEGREE_RE.search(p))
            current["degree"] = parts[degree_idx][:150]
            inst = next((p for p in parts[degree_idx + 1:] if INSTITUTION_RE.search(p)), None)
            if inst:
                current["institution"] = inst[:150]
        elif INSTITUTION_RE.search(line) and not current["institution"]:
            current["institution"] = text[:150]
        years = _YEAR_RE.findall(line)
        if years:
            current["year"] = int(years[-1])
    return [e for e in entries if e["degree"] or e["institution"]][:5]


# --------------------------------------------------------------------------- entry point
def parse_resume(result: TextResult, source_file: str, today: date | None = None) -> CandidateParsed:
    text = result.text
    sections = split_sections(text)
    header = sections.get("header", [])
    contact_lines = header + sections.get("contact", [])

    name = find_name(header, result.name_hint)
    summary_lines = sections.get("summary", [])
    warnings = list(result.warnings)

    parsed = CandidateParsed(
        name=name,
        email=find_email(text),
        phone=find_phone("\n".join(contact_lines)) or find_phone(text),
        city=find_city(contact_lines),
        current_title=find_title(header, name, sections.get("experience", [])),
        skills=find_skills(sections),
        years_experience=find_years(sections, text, today),
        education=find_education(sections.get("education", [])),
        summary=" ".join(summary_lines) or None,
        source_file=source_file,
        parsed_with_ocr=result.used_ocr,
        warnings=warnings,
    )
    for field in ("name", "email", "skills"):
        if not getattr(parsed, field):
            parsed.warnings.append(f"Could not find {field}")
    return parsed
