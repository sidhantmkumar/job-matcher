"""Small, pure normalisation helpers used by the Pydantic schemas and the extractors."""
import hashlib
import html
import re
from datetime import date, datetime, timedelta
from urllib.parse import urljoin, urlsplit, urlunsplit, parse_qsl, urlencode

from dateutil import parser as date_parser

_WS_RE = re.compile(r"[ \t\r\f\v]+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_TAG_RE = re.compile(r"<[^>]+>")
_TRACKING_PARAMS = {"utm_source", "utm_medium", "utm_campaign", "utm_term", "utm_content", "gclid", "fbclid"}


def clean_text(value: str | None) -> str:
    """Strip HTML tags/entities and collapse whitespace, keeping paragraph breaks."""
    if not value:
        return ""
    text = html.unescape(_TAG_RE.sub(" ", value))
    lines = [_WS_RE.sub(" ", line).strip() for line in text.splitlines()]
    return _MULTI_NL_RE.sub("\n\n", "\n".join(lines)).strip()


def normalize_url(url: str, base: str | None = None) -> str:
    """Absolute, lower-case scheme/host, no fragment, no default port, sorted query without trackers."""
    if base:
        url = urljoin(base, url)
    parts = urlsplit(url.strip())
    scheme = parts.scheme.lower()
    host = (parts.hostname or "").lower()
    port = parts.port
    if port and not ((scheme == "http" and port == 80) or (scheme == "https" and port == 443)):
        host = f"{host}:{port}"
    path = parts.path or "/"
    query = urlencode(sorted((k, v) for k, v in parse_qsl(parts.query) if k not in _TRACKING_PARAMS))
    return urlunsplit((scheme, host, path, query, ""))


def is_absolute_http_url(url: str) -> bool:
    parts = urlsplit(url)
    return parts.scheme in ("http", "https") and bool(parts.netloc)


_RELATIVE_DATE_RE = re.compile(r"(\d+)\s*(day|week|month|hour)s?\s+ago", re.I)


def parse_date(value, today: date | None = None) -> date | None:
    """Accepts date/datetime/ISO strings/'March 5, 2024'/'3 days ago'/'today'. Returns None if unknown."""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip().lower()
    today = today or date.today()
    if text in ("today", "just posted", "new"):
        return today
    if text == "yesterday":
        return today - timedelta(days=1)
    m = _RELATIVE_DATE_RE.search(text)
    if m:
        n, unit = int(m.group(1)), m.group(2).lower()
        days = {"hour": 0, "day": n, "week": 7 * n, "month": 30 * n}[unit]
        return today - timedelta(days=days)
    try:
        return date_parser.parse(str(value), fuzzy=True).date()
    except (ValueError, OverflowError):
        return None


_MONEY_RE = re.compile(r"(\d+(?:[.,]\d+)*)\s*([kKmM]|lpa|LPA|lakh|lakhs)?")
_CURRENCY_SYMBOLS = {"$": "USD", "£": "GBP", "€": "EUR", "₹": "INR"}


def _to_number(raw: str, suffix: str | None) -> float:
    number = float(raw.replace(",", ""))
    suffix = (suffix or "").lower()
    if suffix == "k":
        number *= 1_000
    elif suffix == "m":
        number *= 1_000_000
    elif suffix in ("lpa", "lakh", "lakhs"):
        number *= 100_000
    return number


def parse_salary(text: str | None) -> dict:
    """'$80k - $100k per year' -> {'min': 80000, 'max': 100000, 'currency': 'USD', 'period': 'year'}."""
    out = {"min": None, "max": None, "currency": None, "period": None}
    if not text:
        return out
    for symbol, code in _CURRENCY_SYMBOLS.items():
        if symbol in text:
            out["currency"] = code
            break
    for code in ("USD", "EUR", "GBP", "INR"):
        if code in text.upper():
            out["currency"] = code
    lowered = text.lower()
    if "hour" in lowered or "/hr" in lowered:
        out["period"] = "hour"
    elif "month" in lowered:
        out["period"] = "month"
    elif "year" in lowered or "annum" in lowered or "lpa" in lowered or "/yr" in lowered:
        out["period"] = "year"
    if "lpa" in lowered or "lakh" in lowered:
        out["currency"] = out["currency"] or "INR"
    found = [(n, s) for n, s in _MONEY_RE.findall(text) if n.replace(",", "").replace(".", "").isdigit()][:2]
    # In a range like "12-18 LPA" or "80-100k" the unit is written once, after the last number.
    if len(found) == 2 and found[1][1] and not found[0][1]:
        found[0] = (found[0][0], found[1][1])
    numbers = [n for n in (_to_number(n, s) for n, s in found) if n > 0]
    if numbers:
        out["min"] = min(numbers[:2])
        out["max"] = max(numbers[:2])
    return out


def dedupe_keep_order(items) -> list[str]:
    seen, out = set(), []
    for item in items or []:
        item = str(item).strip()
        key = item.lower()
        if item and key not in seen:
            seen.add(key)
            out.append(item)
    return out


def job_fingerprint(source: str, apply_url: str | None, title: str, company: str, location: str | None) -> str:
    """Same posting seen twice (even via different listing pages) -> same fingerprint."""
    if apply_url:
        key = f"{source}|{normalize_url(apply_url)}"
    else:
        key = f"{source}|{title.strip().lower()}|{company.strip().lower()}|{(location or '').strip().lower()}"
    return hashlib.sha256(key.encode()).hexdigest()
