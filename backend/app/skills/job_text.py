"""Reading a job description: which skills are required, which are nice-to-have, how many years.

Job ads are loosely structured, so this works on lines and section headers:

    Requirements:            <- header: following lines are "required"
    - 3+ years of Python     <- required: Python;   experience: 3
    - Docker is a plus       <- "a plus" on the line: this line only is "nice"
    Nice to have:            <- header: following lines are "nice"
    - Kubernetes, Terraform
    Benefits:                <- header: skills here are ignored (perks, not requirements)
    No PHP needed.           <- negated: PHP is ignored (only the "no ... needed" part)

"a plus" works per sentence, not per line. Text before any header counts as "required" - most short ads list their stack up front.
"""
import re

from app.skills.normalizer import SkillTaxonomy, get_taxonomy

_NICE = r"nice[\s-]to[\s-]haves?|good[\s-]to[\s-]haves?|bonus(?:\s+points)?|preferred(?:\s+\w+)?|pluses|desirable|optional|extra credit"
_REQUIRED = (
    r"requirements?|required(?:\s+\w+)?|must[\s-]haves?|minimum\s+qualifications|basic\s+qualifications|"
    r"qualifications|what\s+you(?:'ll|\s+will)?\s+need|what\s+we(?:'re|\s+are)\s+looking\s+for|"
    r"you\s+(?:have|bring|should\s+have)|skills(?:\s+&\s+experience)?|tech(?:nical)?\s+stack|"
    r"technologies|responsibilities|about\s+the\s+role|the\s+role|what\s+you(?:'ll|\s+will)\s+do"
)
_IGNORE = (
    r"benefits|perks|what\s+we\s+offer|compensation|salary|about\s+us|about\s+the\s+company|"
    r"who\s+we\s+are|our\s+culture|equal\s+opportunity|how\s+to\s+apply"
)
_HEADER_RE = re.compile(
    rf"^[\W_]*(?P<head>(?P<nice>{_NICE})|(?P<req>{_REQUIRED})|(?P<ign>{_IGNORE}))\b[^:\n]{{0,30}}:?\s*(?P<rest>.*)$",
    re.IGNORECASE,
)
# Inline markers that make just this line a nice-to-have: "Docker is a plus", "(preferred)".
_INLINE_NICE_RE = re.compile(
    r"\b(?:is\s+a\s+(?:big\s+)?plus|a\s+plus|nice[\s-]to[\s-]have|preferred|bonus|desirable|"
    r"good[\s-]to[\s-]have|would\s+be\s+(?:great|nice|a\s+plus)|familiarity\s+with)\b",
    re.IGNORECASE,
)
# Words that say skills are NOT needed: "No Java or PHP experience needed". Only this part of the
# sentence is skipped ("... - we're a pure Python shop" still counts). At most 60 characters between
# "no" and "needed", so a long sentence isn't swallowed by accident.
_NEGATION_RE = re.compile(r"\b(?:no|without)\b[^.;]{0,60}?\b(?:needed|required|necessary)\b", re.IGNORECASE)
# Sentence end = . ! or ? followed by a space and a capital letter ("Node.js" and ".NET" are not split).
_SENTENCE_SPLIT_RE = re.compile(r"(?<=[.!?])\s+(?=[A-Z])")


def split_job_skills(description: str, taxonomy: SkillTaxonomy | None = None) -> tuple[list[str], list[str]]:
    """Returns (required_skills, nice_to_have_skills). A skill in both lists counts as required."""
    taxonomy = taxonomy or get_taxonomy()
    required: list[str] = []
    nice: list[str] = []
    section = "req"

    for raw_line in (description or "").splitlines():
        line = raw_line.strip()
        if not line:
            continue
        content, line_section = line, section
        m = _HEADER_RE.match(line)
        # A header is short, or ends in ':' - avoids treating "Required to travel..." sentences as headers.
        if m and (line.endswith(":") or ":" in line[:60] or len(line) <= 40):
            kind = "nice" if m.group("nice") else "req" if m.group("req") else "ign"
            rest = m.group("rest").strip()
            if rest:
                content, line_section = rest, kind  # "Nice to have: Docker, K8s" -> only this line
            else:
                section = kind  # header on its own line -> following lines
                continue
        if line_section == "ign":
            continue
        # Inline markers work per sentence: in "We use Rust and C. Linux is a plus." only Linux is nice.
        for sentence in _SENTENCE_SPLIT_RE.split(content):
            target = nice if line_section == "nice" or _INLINE_NICE_RE.search(sentence) else required
            for skill in taxonomy.extract(_NEGATION_RE.sub(" ", sentence)):
                if skill not in target:
                    target.append(skill)

    required_set = set(required)
    return required, [s for s in nice if s not in required_set]


_NUMBER_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
    "seven": 7, "eight": 8, "nine": 9, "ten": 10, "twelve": 12, "fifteen": 15,
}
_EXPERIENCE_RE = re.compile(
    r"(?P<num>\d{1,2}(?:\.\d)?|" + "|".join(_NUMBER_WORDS) + r")"
    r"\s*(?:\+|plus)?\s*(?:(?:-|–|to)\s*\d{1,2}\s*)?\+?\s*"
    r"(?:years?|yrs?)\b(?!\s+(?:old|ago))",
    re.IGNORECASE,
)


def extract_min_experience(text: str) -> float | None:
    """Minimum years of experience a job asks for.

    "3-5 years" -> 3;  "5+ yrs" -> 5;  "at least two years" -> 2.
    Several mentions ("2+ years of Docker, 5+ years of backend") -> the largest minimum (5),
    because the overall bar is the strictest one. Ignores "years old" / "years ago" and
    implausible values (> 30).
    """
    values = []
    for m in _EXPERIENCE_RE.finditer(text or ""):
        raw = m.group("num").lower()
        value = float(_NUMBER_WORDS.get(raw, raw) if raw in _NUMBER_WORDS else raw)
        if 0 < value <= 30:
            values.append(value)
    return max(values) if values else None
