"""Breadth-first crawler.

For each URL taken from the front of the queue:
    allowed domain? -> robots.txt allows? -> rate-limit wait -> fetch (with retries)
    -> extractor.extract(page) -> save jobs -> queue new links at depth + 1

Guarantees:
* each normalised URL is fetched at most once (the `seen` set, which includes redirect targets)
* only allow-listed domains are ever requested (also checked on every redirect hop)
* max_depth and max_pages are hard limits
* one bad page (network error, HTTP error, extractor bug, invalid job) is logged and skipped,
  never ends the crawl
* state is checkpointed, so a crashed/restarted crawl continues where it stopped
"""
import time
from collections import deque
from collections.abc import Callable
from dataclasses import asdict, dataclass, field

from bs4 import BeautifulSoup
from pydantic import ValidationError

from app.crawler.domains import allowed_by, host_of
from app.crawler.fetcher import FetchError, Fetcher, FetchResponse
from app.crawler.politeness import DomainRateLimiter, RobotsCache, fetch_with_retries
from app.extractors.base import Extractor, Page
from app.normalize import is_absolute_http_url, normalize_url
from app.schemas import CrawlParams, JobIn

SKIP_EXTENSIONS = (
    ".pdf", ".jpg", ".jpeg", ".png", ".gif", ".svg", ".webp", ".ico", ".css", ".js", ".zip",
    ".gz", ".mp4", ".mp3", ".woff", ".woff2", ".ttf", ".xml", ".json", ".doc", ".docx",
)
CHECKPOINT_EVERY = 5


def looks_like_js_shell(html: str) -> bool:
    """Heuristic: page has scripts but almost no visible text -> content is rendered client-side.

    Typical single-page app: <div id="app">Loading...</div><script src="app.js">.
    """
    soup = BeautifulSoup(html or "", "html.parser")
    if not soup.find("script"):
        return False
    for tag in soup(["script", "style", "noscript", "template"]):
        tag.decompose()
    visible = " ".join(soup.get_text(" ", strip=True).split())
    return len(visible) < 250


@dataclass
class CrawlStats:
    pages_fetched: int = 0
    pages_failed: int = 0
    blocked_by_robots: int = 0
    jobs_found: int = 0
    jobs_created: int = 0
    jobs_updated: int = 0
    jobs_unchanged: int = 0
    jobs_invalid: int = 0
    fetched_with_browser: int = 0
    errors: dict = field(default_factory=dict)  # reason -> count

    def count_error(self, reason: str) -> None:
        self.errors[reason] = self.errors.get(reason, 0) + 1


class Crawler:
    def __init__(
        self,
        params: CrawlParams,
        extractor: Extractor,
        http_fetcher: Fetcher,
        ctx,                                        # TaskContext (or a test double)
        save_job: Callable[[JobIn], str],           # returns "created" / "updated" / "unchanged"
        enrich_job: Callable[[dict], dict] = lambda d: d,
        browser_factory: Callable[[], Fetcher | None] | None = None,
        user_agent: str = "JobMatcherBot",
        delay_seconds: float = 1.0,
        max_retries: int = 3,
        max_retry_wait: float = 60.0,
        sleep: Callable[[float], None] = time.sleep,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.params = params
        self.extractor = extractor
        self.http = http_fetcher
        self.browser_factory = browser_factory
        self.browser: Fetcher | None = None
        self._browser_unavailable = False
        self._js_hosts: set[str] = set()  # hosts seen to need JavaScript: go straight to the browser
        self.ctx = ctx
        self.save_job = save_job
        self.enrich_job = enrich_job
        self.max_retries = max_retries
        self.max_retry_wait = max_retry_wait
        self.sleep = sleep
        self.limiter = DomainRateLimiter(delay_seconds, sleep=sleep, clock=clock)
        self.robots = RobotsCache(
            user_agent,
            fetch_robots=lambda url: self._fetch(self.http, url),
            on_delay=self.limiter.set_interval,
            log=ctx.log,
        )
        self.stats = CrawlStats()
        self.queue: deque[tuple[str, int]] = deque()
        self.seen: set[str] = set()

    # ------------------------------------------------------------------ public
    def run(self) -> dict:
        self._restore_or_seed()
        p = self.params
        self.ctx.log(
            f"Crawling {p.seed_url} with extractor '{self.extractor.name}' "
            f"(max_depth={p.max_depth}, max_pages={p.max_pages}, domains={p.allowed_domains})"
        )
        while self.queue and self.stats.pages_fetched + self.stats.pages_failed < p.max_pages:
            self.ctx.check_cancelled()
            url, depth = self.queue.popleft()
            self._process(url, depth)
            done = self.stats.pages_fetched + self.stats.pages_failed
            self.ctx.set_progress(done, total=min(p.max_pages, done + len(self.queue)))
            if done % CHECKPOINT_EVERY == 0:
                self._checkpoint()

        if self.queue:
            self.ctx.log(f"Reached max_pages={p.max_pages}; {len(self.queue)} queued URL(s) not visited")
        return asdict(self.stats)

    # ------------------------------------------------------------------ one page
    def _process(self, url: str, depth: int) -> None:
        if not self.robots.allowed(url):
            self.stats.blocked_by_robots += 1
            self.ctx.log(f"Skipped (robots.txt): {url}")
            return

        # Plain HTTP by default. The browser is used when forced by params, when the extractor
        # says this URL needs it, or when this host already turned out to need JavaScript.
        forced = self.params.use_browser
        want_browser = forced if forced is not None else (
            self.extractor.wants_browser(url) or host_of(url) in self._js_hosts
        )
        fetcher = self._get_browser() if want_browser else None
        fetcher = fetcher or self.http

        fetched = self._fetch_page(fetcher, url, depth)
        if fetched is None:
            return
        resp, page, result = fetched

        # Auto-detect: HTTP gave an empty JavaScript shell -> render it in the browser instead.
        if (resp.fetched_with == "http" and forced is not False and not result.jobs and not result.links
                and looks_like_js_shell(resp.text)):
            browser = self._get_browser()
            if browser is not None:
                self.ctx.log(f"{url} looks JavaScript-rendered; re-fetching with headless browser")
                self._js_hosts.add(host_of(url))
                self.stats.pages_fetched -= 1  # same page; count it once
                fetched = self._fetch_page(browser, url, depth)
                if fetched is None:
                    return
                resp, page, result = fetched

        new_jobs = self._save_jobs(result.jobs, page)
        queued = self._enqueue_links(result.links, page.url, depth)
        via = " [browser]" if resp.fetched_with == "browser" else ""
        self.ctx.log(f"[d{depth}] {url}{via} -> {len(result.jobs)} job(s) ({new_jobs} new), {queued} new link(s)")

    def _fetch_page(self, fetcher: Fetcher, url: str, depth: int):
        """Fetch + extract one page. Returns (response, page, result) or None if it failed (already logged)."""
        try:
            resp = self._fetch(fetcher, url)
        except FetchError as exc:
            self._fail(url, exc.reason)
            return None
        if resp.status >= 400:
            self._fail(url, f"HTTP {resp.status}")
            return None
        if "html" not in resp.content_type.lower():
            self._fail(url, f"not HTML ({resp.content_type or 'unknown type'})")
            return None

        self.seen.update(normalize_url(u) for u in [*resp.redirects, resp.url])
        self.stats.pages_fetched += 1
        if resp.fetched_with == "browser":
            self.stats.fetched_with_browser += 1

        page = Page(url=resp.url, html=resp.text, status=resp.status, depth=depth, fetched_with=resp.fetched_with)
        try:
            result = self.extractor.extract(page)
        except Exception as exc:  # noqa: BLE001 - extractor bug on one page must not end the crawl
            self.stats.count_error("extractor error")
            self.ctx.error(f"Extractor failed on {url}: {type(exc).__name__}: {exc}")
            return None
        return resp, page, result

    def _get_browser(self) -> Fetcher | None:
        """Start the headless browser on first use only (it costs ~1s and ~150 MB)."""
        if self.browser is None and not self._browser_unavailable and self.browser_factory:
            self.browser = self.browser_factory()
            if self.browser is None:
                self._browser_unavailable = True
                self.ctx.warn("Page needs JavaScript but no headless browser is available; using plain HTTP")
        return self.browser

    def close(self) -> None:
        if self.browser is not None and hasattr(self.browser, "close"):
            self.browser.close()

    def _fetch(self, fetcher: Fetcher, url: str) -> FetchResponse:
        def one_attempt(u: str) -> FetchResponse:
            self.limiter.wait(host_of(u))
            return fetcher.fetch(u)

        return fetch_with_retries(
            one_attempt, url, self.max_retries, sleep=self.sleep, log=self.ctx.warn, max_wait=self.max_retry_wait
        )

    def _fail(self, url: str, reason: str) -> None:
        self.stats.pages_failed += 1
        self.stats.count_error(reason.split(":")[0])
        self.ctx.warn(f"Failed {url}: {reason}")

    # ------------------------------------------------------------------ jobs & links
    def _save_jobs(self, raw_jobs: list[dict], page: Page) -> int:
        created = 0
        for raw in raw_jobs:
            self.stats.jobs_found += 1
            raw = {"source": self.extractor.name, "source_url": page.url, **raw}
            try:
                job = JobIn(**self.enrich_job(raw))
            except ValidationError as exc:
                self.stats.jobs_invalid += 1
                problems = "; ".join(f"{'.'.join(map(str, e['loc']))}: {e['msg']}" for e in exc.errors()[:3])
                self.ctx.warn(f"Invalid job on {page.url} skipped ({problems})")
                continue
            outcome = self.save_job(job)
            setattr(self.stats, f"jobs_{outcome}", getattr(self.stats, f"jobs_{outcome}") + 1)
            created += outcome == "created"
        return created

    def _enqueue_links(self, links: list[str], base_url: str, depth: int) -> int:
        if depth >= self.params.max_depth:
            return 0
        added = 0
        for link in links:
            url = self._clean_link(link, base_url)
            if url and url not in self.seen:
                self.seen.add(url)
                self.queue.append((url, depth + 1))
                added += 1
        return added

    def _clean_link(self, link: str, base_url: str) -> str | None:
        link = (link or "").strip()
        if not link or link.startswith(("#", "mailto:", "tel:", "javascript:", "data:")):
            return None
        try:
            url = normalize_url(link, base=base_url)
        except ValueError:
            return None
        if not is_absolute_http_url(url):
            return None
        if url.split("?")[0].lower().endswith(SKIP_EXTENSIONS):
            return None
        if not allowed_by(host_of(url), self.params.allowed_domains):
            return None
        return url

    # ------------------------------------------------------------------ checkpoint / resume
    def _checkpoint(self) -> None:
        self.ctx.save_checkpoint({
            "queue": list(self.queue),
            "seen": sorted(self.seen),
            "stats": asdict(self.stats),
        })

    def _restore_or_seed(self) -> None:
        cp = getattr(self.ctx, "checkpoint", None) or {}
        if cp.get("queue") is not None and cp.get("seen"):
            self.queue = deque((u, d) for u, d in cp["queue"])
            self.seen = set(cp["seen"])
            self.stats = CrawlStats(**cp.get("stats", {}))
            self.ctx.warn(
                f"Resuming crawl: {self.stats.pages_fetched} page(s) already done, {len(self.queue)} queued"
            )
            return
        seed = normalize_url(self.params.seed_url)
        self.queue.append((seed, 0))
        self.seen.add(seed)
