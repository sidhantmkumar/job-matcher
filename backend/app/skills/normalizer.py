"""Skill normalisation and extraction, driven by taxonomy.toml.

Two entry points, for two different situations:

* normalize(raw) / normalize_list(items) - for values that are ALREADY known to be skills
  (a resume's "Skills" section, a job board's tag list). "go" here clearly means Go.
* extract(text) - for free text (job descriptions, resume summaries). Here "go" is usually
  the verb, so ambiguous words only count under the rules in taxonomy.toml [rules].
"""
import difflib
import re
import tomllib
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

TAXONOMY_PATH = Path(__file__).with_name("taxonomy.toml")

# Characters / words that make a short ambiguous token look like part of a skills list.
_LIST_SEPARATORS = set(",;/|•·()[]:\n\t*")
_PREV_SEP = _LIST_SEPARATORS | {"-"}  # "- Go" bullet, but NOT "C-level" (that's a next-char hyphen)
_CONTEXT_PREV_WORDS = {"with", "in", "and", "or", "using", "including", "like", "of"}
# Words that may follow an ambiguous skill ("with Go is a plus", "k8s and Helm in production").
# Safe because a list word must ALSO come before it: "ready to go in" still fails ("to").
_CONTEXT_NEXT_WORDS = {"and", "or", "programming", "language", "developer", "developers", "experience", "skills",
                       "is", "in", "for", "on"}
_SEP_IN_ALIAS = re.compile(r"[\s.\-_]+")
_FUZZY_CUTOFF = 0.9
_FUZZY_MIN_LEN = 5


def skill_key(text: str) -> str:
    """Lookup key: case, spaces, dots, dashes and underscores don't matter; ++ and # do.

    "Node.js" == "nodejs" == "node js";  "C++" -> "cpp";  "C#" -> "csharp";  "C" -> "c".
    """
    text = text.strip().lower().replace("++", "pp").replace("#", "sharp")
    return re.sub(r"[^a-z0-9]", "", text)


def _alias_pattern(alias: str) -> str:
    """Regex for one alias that tolerates separator variations: "node.js" also matches "node js"."""
    lead = r"\." if alias.startswith(".") else ""  # ".NET" must keep its dot, else "net" would match
    body = alias[1:] if lead else alias
    parts = [re.escape(p) for p in _SEP_IN_ALIAS.split(body) if p]
    return lead + r"[\s.\-_]?".join(parts)


@dataclass(frozen=True)
class Skill:
    name: str
    category: str


class SkillTaxonomy:
    def __init__(self, data: dict):
        rules = data.get("rules", {})
        implies = data.get("implies", {})
        self.skills: dict[str, Skill] = {}          # canonical name -> Skill
        self._by_key: dict[str, str] = {}           # key -> canonical name
        surfaces: list[str] = []                    # every written form, for the text regex

        for category, entries in data.items():
            if category in ("rules", "implies"):
                continue
            for canonical, aliases in entries.items():
                self.skills[canonical] = Skill(canonical, category)
                for form in [canonical, *aliases]:
                    key = skill_key(form)
                    if not key:
                        continue
                    other = self._by_key.get(key)
                    if other and other != canonical:
                        raise ValueError(f"taxonomy conflict: '{form}' maps to both {other} and {canonical}")
                    self._by_key[key] = canonical
                    surfaces.append(form)

        self._case_sensitive: dict[str, set[str]] = {}
        for form in rules.get("case_sensitive", []):
            self._case_sensitive.setdefault(skill_key(form), set()).add(form)
        self._needs_context = {skill_key(f) for f in rules.get("needs_context", [])}

        self.implies: dict[str, list[str]] = {}
        for skill, implied in implies.items():
            for name in [skill, *implied]:
                if name not in self.skills:
                    raise ValueError(f"taxonomy [implies] refers to unknown skill '{name}'")
            self.implies[skill] = list(implied)

        # Longest first so "Spring Boot" wins over "Spring" and "React Native" over "React".
        unique = sorted(set(surfaces), key=lambda s: (-len(s), s))
        alternation = "|".join(_alias_pattern(s) for s in unique)
        # Not glued to letters/digits on either side; "C" must not match inside "C++" / "C#",
        # "Java" must not match inside "JavaScript".
        self._text_re = re.compile(rf"(?<![A-Za-z0-9])(?:{alternation})(?![A-Za-z0-9+#])", re.IGNORECASE)
        self._fuzzy_keys = [k for k in self._by_key if len(k) >= _FUZZY_MIN_LEN]

    # ------------------------------------------------------------------ explicit skills
    def normalize(self, raw: str, fuzzy: bool = True) -> str | None:
        """Canonical name for something already known to be a skill, or None if unknown."""
        key = skill_key(raw)
        if not key:
            return None
        if key in self._by_key:
            return self._by_key[key]
        if fuzzy and len(key) >= _FUZZY_MIN_LEN:  # typos: "Javascirpt", "Kubernets"
            close = difflib.get_close_matches(key, self._fuzzy_keys, n=1, cutoff=_FUZZY_CUTOFF)
            # A known skill plus extra letters is a different word, not a typo ("Scalar" is not Scala).
            if close and not key.startswith(close[0]):
                return self._by_key[close[0]]
        return None

    def normalize_list(self, items, keep_unknown: bool = True) -> list[str]:
        """Normalise a list of skills, de-duplicated, order kept.

        Unknown items are kept (tidied) by default so nothing a person wrote is silently lost;
        they still count in matching if a job uses exactly the same term.
        """
        out, seen = [], set()
        for raw in items or []:
            raw = str(raw).strip(" \t\n-•*·.,;")
            if not raw or len(raw) > 60:
                continue
            name = self.normalize(raw)
            if name is None:
                if not keep_unknown:
                    continue
                name = raw
            if name.lower() not in seen:
                seen.add(name.lower())
                out.append(name)
        return out

    # ------------------------------------------------------------------ free text
    def extract(self, text: str) -> list[str]:
        """All known skills mentioned in free text, in order of first appearance."""
        if not text:
            return []
        out, seen = [], set()
        for m in self._text_re.finditer(text):
            surface = m.group(0)
            key = skill_key(surface)
            canonical = self._by_key.get(key)
            if canonical is None or canonical in seen:
                continue
            allowed_cases = self._case_sensitive.get(key)
            if allowed_cases and surface not in allowed_cases:
                continue
            if key in self._needs_context and not self._in_list_context(text, m.start(), m.end()):
                continue
            seen.add(canonical)
            out.append(canonical)
        return out

    @staticmethod
    def _in_list_context(text: str, start: int, end: int) -> bool:
        i = start - 1
        while i >= 0 and text[i] == " ":
            i -= 1
        if i < 0 or text[i] in _PREV_SEP:
            prev_ok = True
        else:
            word = re.search(r"([A-Za-z]+)$", text[: i + 1])
            prev_ok = bool(word and word.group(1).lower() in _CONTEXT_PREV_WORDS)

        j = end
        while j < len(text) and text[j] == " ":
            j += 1
        if j >= len(text) or text[j] in _LIST_SEPARATORS or text[j] == ".":
            next_ok = True
        else:
            word = re.match(r"[A-Za-z]+", text[j:])
            next_ok = bool(word and word.group(0).lower() in _CONTEXT_NEXT_WORDS)
        return prev_ok and next_ok

    # ------------------------------------------------------------------ helpers
    def category(self, name: str) -> str | None:
        skill = self.skills.get(name)
        return skill.category if skill else None

    def implied_by(self, skills) -> dict[str, str]:
        """{implied skill: the skill that implies it}, following chains (Next.js -> React -> JavaScript).

        Skills the person already lists explicitly are not included.
        """
        have = set(skills)
        result: dict[str, str] = {}
        frontier = [(s, s) for s in skills]
        while frontier:
            skill, origin = frontier.pop()
            for implied in self.implies.get(skill, []):
                if implied not in have and implied not in result:
                    result[implied] = origin
                    frontier.append((implied, origin))
        return result


@lru_cache
def get_taxonomy() -> SkillTaxonomy:
    with TAXONOMY_PATH.open("rb") as f:
        return SkillTaxonomy(tomllib.load(f))
