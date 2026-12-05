import pytest

from app.schemas import JobIn
from app.skills import extract_min_experience, get_taxonomy, skill_key, split_job_skills
from app.skills.normalizer import SkillTaxonomy

tax = get_taxonomy()


# ------------------------------------------------------------------ keys & explicit normalisation
@pytest.mark.parametrize(
    "a, b",
    [("Node.js", "nodejs"), ("Node JS", "node-js"), ("C++", "c++"), ("REACT_JS", "react js")],
)
def test_skill_key_ignores_case_and_separators(a, b):
    assert skill_key(a) == skill_key(b)


def test_skill_key_keeps_cpp_csharp_c_distinct():
    assert len({skill_key("C"), skill_key("C++"), skill_key("C#")}) == 3


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("JS", "JavaScript"),               # brief's example
        ("ReactJS", "React"),               # brief's example
        ("react.js", "React"),
        ("golang", "Go"),
        ("go", "Go"),                       # in an explicit list "go" means Go
        ("k8s", "Kubernetes"),
        ("Postgres", "PostgreSQL"),
        ("sklearn", "scikit-learn"),
        (".net core", ".NET"),
        ("c#", "C#"),
        ("Javascirpt", "JavaScript"),       # typo -> fuzzy
        ("Kubernets", "Kubernetes"),        # typo -> fuzzy
    ],
)
def test_normalize_known_skills(raw, expected):
    assert tax.normalize(raw) == expected


@pytest.mark.parametrize("raw", ["Scalar", "Basket weaving", "", "   "])
def test_normalize_unknown_returns_none(raw):
    assert tax.normalize(raw) is None


def test_normalize_list_dedupes_and_keeps_unknown():
    out = tax.normalize_list(["JS", "javascript", "ReactJS", "Basket Weaving", "  - Docker.", "react"])
    assert out == ["JavaScript", "React", "Basket Weaving", "Docker"]
    assert tax.normalize_list(["JS", "Basket Weaving"], keep_unknown=False) == ["JavaScript"]


# ------------------------------------------------------------------ free text
def test_extract_finds_skills_with_punctuation():
    text = "Stack: Python, React.js and PostgreSQL / Redis. We use C++, C# and .NET with CI/CD."
    assert tax.extract(text) == ["Python", "React", "PostgreSQL", "Redis", "C++", "C#", ".NET", "CI/CD"]


def test_extract_ignores_everyday_words():
    text = "We are going to go far. Take some rest. Send your CV. C-level reports. Plan C."
    assert tax.extract(text) == []


def test_extract_ambiguous_words_in_list_context():
    assert tax.extract("Experience with Go, Rust and R.") == ["Go", "Rust", "R"]
    assert "Go" not in tax.extract("Go to the website and apply")


def test_extract_word_boundaries():
    assert tax.extract("JavaScript developer") == ["JavaScript"]       # not also Java
    assert tax.extract("Spring Boot microservices") == ["Spring Boot", "Microservices"]  # longest wins
    assert tax.extract("net income, dotnet") == [".NET"]               # "net" alone is not .NET


def test_implied_skills_follow_chains_and_skip_owned():
    assert tax.implied_by(["Next.js"]) == {"React": "Next.js", "JavaScript": "Next.js"}
    assert "Python" not in tax.implied_by(["Django", "Python"])


# ------------------------------------------------------------------ taxonomy validation
def test_taxonomy_rejects_conflicting_aliases():
    with pytest.raises(ValueError, match="conflict"):
        SkillTaxonomy({"x": {"Go": ["golang"], "Golang Tools": ["golang"]}})


def test_taxonomy_rejects_unknown_implied_skill():
    with pytest.raises(ValueError, match="unknown skill"):
        SkillTaxonomy({"x": {"Django": []}, "implies": {"Django": ["Pythn"]}})


# ------------------------------------------------------------------ job descriptions
JOB_DESCRIPTION = """About the role
We build data products in Python.

Requirements:
- 3+ years of Python and Django
- Experience with PostgreSQL, Docker
- Kubernetes is a plus

Nice to have:
- Terraform, AWS
- More Python scripting

Benefits:
- Free Excel training
"""


def test_split_required_and_nice():
    required, nice = split_job_skills(JOB_DESCRIPTION)
    assert required == ["Python", "Django", "PostgreSQL", "Docker"]
    # Kubernetes: inline "is a plus". Python under "Nice to have" stays required. Excel is a benefit.
    assert nice == ["Kubernetes", "Terraform", "AWS"]


def test_inline_header_affects_only_its_line():
    required, nice = split_job_skills("Preferred: Docker\nMust know Java")
    assert required == ["Java"] and nice == ["Docker"]


@pytest.mark.parametrize(
    "text, expected",
    [
        ("3-5 years experience", 3),
        ("5+ yrs backend; 2 years of Docker", 5),
        ("at least two years", 2),
        ("minimum of 4 years", 4),
        ("our company is 20 years old", None),
        ("founded 10 years ago", None),
        ("no experience needed", None),
    ],
)
def test_min_experience(text, expected):
    assert extract_min_experience(text) == expected


# ------------------------------------------------------------------ schema integration
def test_job_schema_normalises_skill_synonyms():
    job = JobIn(
        title="Dev", company="Acme", source="t",
        required_skills=["JS", "ReactJS", "javascript"], nice_to_have_skills=["k8s", "react"],
    )
    assert job.required_skills == ["JavaScript", "React"]
    assert job.nice_to_have_skills == ["Kubernetes"]


# ------------------------------------------------------------------ fixes found by the evaluation (step 11)
def test_excel_the_verb_is_not_the_tool():
    assert "Excel" not in tax.extract("You will excel at building relationships.")
    assert "Excel" in tax.extract("Clean data in Excel")
    assert tax.normalize("excel") == "Excel"  # an explicit skills list still works in lower case


def test_ambiguous_word_followed_by_is_or_in():
    assert "Go" in tax.extract("Experience with Go is a plus.")
    assert "Helm" in tax.extract("- k8s and Helm in production")
    assert "Go" not in tax.extract("Ready to go in style?")  # "to" before it is not a list word


def test_ts_tag_means_typescript():
    assert tax.normalize("TS") == "TypeScript"


def test_negated_skills_are_ignored_but_rest_of_sentence_counts():
    required, nice = split_job_skills("No Java or PHP experience needed - we're a pure Python shop.")
    assert required == ["Python"] and nice == []


def test_negation_only_covers_its_own_clause():
    required, _ = split_job_skills("3+ years of Python required; no relocation needed.")
    assert required == ["Python"]


def test_a_plus_applies_per_sentence_not_per_line():
    required, nice = split_job_skills("We use Rust, C, and some Lua. Experience with embedded Linux is a plus.")
    assert required == ["Rust", "C", "Lua"]
    assert nice == ["Linux"]


def test_spring_the_season_is_not_the_framework():
    # Found in the README hand check (step 13): Fake Python Jobs filler text "look call spring establish".
    assert "Spring" not in tax.extract("Admit Mrs look call spring establish together record.")
    assert "Spring" in tax.extract("Requirements: Java, Spring, Hibernate")
    assert tax.normalize("spring") == "Spring"  # explicit skills lists are not case-sensitive
