"""Being a polite crawler: per-domain rate limiting, retries with backoff, robots.txt."""
import random
import time
import urllib.robotparser
from collections.abc import Callable
from email.utils import parsedate_to_datetime
from datetime import datetime, timezone

from app.crawler.domains import host_of
from app.crawler.fetcher import FetchError, FetchResponse

RETRY_STATUSES = {429, 500, 502, 503, 504}


# --------------------------------------------------------------------------- rate limiting
class DomainRateLimiter:
    """At most one request per `interval` seconds to each host (other hosts don't wait)."""

    def __init__(self, default_interval: float, sleep: Callable[[float], None] = time.sleep,
                 clock: Callable[[], float] = time.monotonic):
        self.default_interval = default_interval
        self.sleep, self.clock = sleep, clock
        self._last: dict[str, float] = {}
        self._interval: dict[str, float] = {}

    def set_interval(self, host: str, seconds: float) -> None:
        """robots.txt Crawl-delay can only make us slower, never faster than our default."""
        self._interval[host] = max(self.default_interval, seconds)

    def wait(self, host: str) -> float:
        interval = self._interval.get(host, self.default_interval)
        last = self._last.get(host)
        waited = 0.0
        if last is not None:
            waited = max(0.0, last + interval - self.clock())
            if waited:
                self.sleep(waited)
        self._last[host] = self.clock()
        return waited


# --------------------------------------------------------------------------- retries
def retry_after_seconds(value: str | None) -> float | None:
    """Retry-After header: either seconds ("120") or an HTTP date."""
    if not value:
        return None
    value = value.strip()
    if value.isdigit():
        return float(value)
    try:
        when = parsedate_to_datetime(value)
        return max(0.0, (when - datetime.now(timezone.utc)).total_seconds())
    except (TypeError, ValueError):
        return None


def backoff_delay(attempt: int, base: float = 1.0, cap: float = 30.0) -> float:
    """Exponential backoff with jitter: ~1s, 2s, 4s, 8s... (+0-50% random, so many
    clients retrying at once don't hit the server in lock-step)."""
    delay = min(cap, base * (2 ** attempt))
    return delay * (1 + random.random() * 0.5)


def fetch_with_retries(
    fetch: Callable[[str], FetchResponse],
    url: str,
    max_retries: int,
    sleep: Callable[[float], None] = time.sleep,
    log: Callable[[str], None] = lambda msg: None,
    max_wait: float = 60.0,
) -> FetchResponse:
    """Retry timeouts / network errors / 429 / 5xx. Other 4xx are final (retrying won't help).

    Returns the last response even if it is still an error status; raises FetchError if the
    final attempt could not connect at all.
    """
    for attempt in range(max_retries + 1):
        last_try = attempt == max_retries
        try:
            resp = fetch(url)
        except FetchError as exc:
            if not exc.retryable or last_try:
                raise
            delay = backoff_delay(attempt)
            log(f"{exc.reason}; retry {attempt + 1}/{max_retries} in {delay:.1f}s")
        else:
            if resp.status not in RETRY_STATUSES or last_try:
                return resp
            delay = retry_after_seconds(resp.headers.get("retry-after")) if resp.status in (429, 503) else None
            delay = backoff_delay(attempt) if delay is None else delay
            log(f"HTTP {resp.status}; retry {attempt + 1}/{max_retries} in {delay:.1f}s")
        sleep(min(delay, max_wait))
    raise AssertionError("unreachable")


# --------------------------------------------------------------------------- robots.txt
class RobotsCache:
    """Downloads and caches robots.txt once per host, following RFC 9309:

    * 2xx  -> obey the rules in the file
    * 4xx  -> no usable robots.txt: everything allowed
    * 5xx / 429 / network failure (after retries) -> "unreachable": treat as disallow-all,
      because we can't know what the owner wants
    """

    def __init__(self, user_agent: str, fetch_robots: Callable[[str], FetchResponse],
                 on_delay: Callable[[str, float], None] = lambda host, delay: None,
                 log: Callable[[str], None] = lambda msg: None):
        self.user_agent = user_agent
        self.fetch_robots = fetch_robots
        self.on_delay = on_delay
        self.log = log
        self._parsers: dict[str, urllib.robotparser.RobotFileParser] = {}

    def allowed(self, url: str) -> bool:
        return self._parser_for(url).can_fetch(self.user_agent, url)

    def _parser_for(self, url: str) -> urllib.robotparser.RobotFileParser:
        from urllib.parse import urlsplit

        parts = urlsplit(url)
        origin = f"{parts.scheme}://{parts.netloc}"
        if origin in self._parsers:
            return self._parsers[origin]

        parser = urllib.robotparser.RobotFileParser()
        robots_url = origin + "/robots.txt"
        try:
            resp = self.fetch_robots(robots_url)
            status = resp.status
        except FetchError as exc:
            resp, status = None, None
            self.log(f"robots.txt unreachable for {origin} ({exc.reason}); not crawling this host")

        if status is not None and 200 <= status < 300:
            parser.parse(resp.text.splitlines())
            self.log(f"robots.txt loaded for {origin}")
        elif status is not None and 400 <= status < 500 and status != 429:
            parser.allow_all = True
            self.log(f"No robots.txt for {origin} (HTTP {status}); all paths allowed")
        else:
            parser.disallow_all = True
            if status is not None:
                self.log(f"robots.txt for {origin} returned HTTP {status}; treating host as disallowed")
        parser.modified()  # marks it as loaded; can_fetch() refuses everything otherwise

        delay = parser.crawl_delay(self.user_agent)
        if delay:
            self.on_delay(host_of(url), float(delay))
            self.log(f"robots.txt Crawl-delay for {origin}: {delay}s")
        self._parsers[origin] = parser
        return parser
