"""Domain allow-list checks shared by the API (validation) and the crawler (every request/redirect)."""
from urllib.parse import urlsplit

from app.config import get_settings


def host_of(url: str) -> str:
    return (urlsplit(url).hostname or "").lower()


def domain_matches(host: str, domain: str) -> bool:
    """'jobs.example.com' matches 'example.com'; 'badexample.com' does not."""
    host, domain = host.lower().rstrip("."), domain.lower().lstrip(".").rstrip(".")
    return host == domain or host.endswith("." + domain)


def allowed_by(host: str, domains: list[str]) -> bool:
    return any(d == "*" or domain_matches(host, d) for d in domains)


def globally_allowed(host: str) -> bool:
    return allowed_by(host, get_settings().allowed_domain_list)
