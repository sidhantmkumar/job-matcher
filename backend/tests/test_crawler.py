"""Crawler tests against a simulated website (httpx.MockTransport) - no network access."""
from collections import Counter

import httpx
import pytest
from bs4 import BeautifulSoup
from pydantic import ValidationError

from app.crawler.engine import Crawler
from app.crawler.fetcher import HttpFetcher
from app.crawler.politeness import backoff_delay, retry_after_seconds
from app.db import SessionLocal
from app.extractors.base import ExtractResult, Extractor, Page
from app.jobs.enrich import enrich_job
from app.jobs.store import save_job
from app.models import Job
from app.schemas import CrawlParams, JobIn
from app.tasks.context import TaskCancelled

ROBOTS = "User-agent: *\nDisallow: /private\nCrawl-delay: 2\n"


def html(body: str) -> str:
    return f"<html><body>{body}</body></html>"


def job_div(title: str, company: str = "Acme", desc: str = "Requirements: Python, Docker") -> str:
    return f'<div class="job" data-title="{title}" data-company="{company}" data-desc="{desc}"></div>'


SITE = {
    "/robots.txt": ROBOTS,
    "/": html(
        '<a href="/page2">p2</a> <a href="/private/secret">no</a> <a href="/jobs/1">j1</a>'
        '<a href="/jobs/1#apply">dup</a> <a href="/jobs/1?utm_source=feed">dup2</a>'
        '<a href="https://evil.test/steal">offsite</a> <a href="/broken">b</a> <a href="/flaky">f</a>'
        '<a href="/brochure.pdf">pdf</a> <a href="mailto:hr@jobs.test">mail</a> <a href="/bad-job">bad</a>'
        '<a href="/crash">crash</a> <a href="/redirect">r</a>'
    ),
    "/jobs/1": html(job_div("Python Developer")),
    "/page2": html('<a href="/jobs/2">j2</a> <a href="/">home</a>'),
    "/jobs/2": html(job_div("Data Engineer", desc="Must have: SQL, Apache Spark. 3+ years")),
    "/bad-job": html(job_div("")),  # empty title -> invalid
    "/crash": html("<p>extractor will raise here</p>"),
}


class FakeSite:
    """A tiny web server in memory. Records every request so tests can count fetches."""

    def __init__(self, pages=None, robots_status=200):
        self.pages = dict(SITE if pages is None else pages)
        self.robots_status = robots_status
        self.requests: Counter = Counter()
        self.flaky_calls = 0

    def __call__(self, request: httpx.Request) -> httpx.Response:
        host, path = request.url.host, request.url.path
        self.requests[f"{host}{path}"] += 1
        if host != "jobs.test":
            return httpx.Response(200, text=html("other site"), headers={"content-type": "text/html"})
        if path == "/robots.txt":
            if self.robots_status != 200:
                return httpx.Response(self.robots_status)
            return httpx.Response(200, text=self.pages.get(path, ""), headers={"content-type": "text/plain"})
        if path == "/broken":
            return httpx.Response(500)
        if path == "/flaky":
            self.flaky_calls += 1
            if self.flaky_calls == 1:
                return httpx.Response(429, headers={"retry-after": "7"})
            return httpx.Response(200, text=html(job_div("Flaky But Fine")), headers={"content-type": "text/html"})
        if path == "/redirect":
            return httpx.Response(302, headers={"location": "https://evil.test/internal"})
        if path == "/timeout":
            raise httpx.ReadTimeout("slow", request=request)
        if path in self.pages:
            return httpx.Response(200, text=self.pages[path], headers={"content-type": "text/html; charset=utf-8"})
        return httpx.Response(404)


class DivExtractor(Extractor):
    """Test extractor: jobs are <div class="job" data-...>, follow every <a>."""

    name = "test_divs"
    domains = ("jobs.test",)

    def extract(self, page: Page) -> ExtractResult:
        if page.url.endswith("/crash"):
            raise RuntimeError("boom")
        soup = BeautifulSoup(page.html, "html.parser")
        jobs = [
            {
                "title": d["data-title"],
                "company": d["data-company"],
                "description": d["data-desc"],
                "apply_url": page.url,
            }
            for d in soup.select("div.job")
        ]
        return ExtractResult(jobs=jobs, links=[a["href"] for a in soup.select("a[href]")])


class FakeCtx:
    def __init__(self, checkpoint=None, cancel_after=None):
        self.params, self.checkpoint = {}, checkpoint or {}
        self.logs: list[tuple[str, str]] = []
        self.progress = []
        self.cancel_after = cancel_after
        self.checks = 0

    def log(self, m, level="INFO"):
        self.logs.append((level, m))

    def warn(self, m):
        self.log(m, "WARN")

    def error(self, m):
        self.log(m, "ERROR")

    def set_progress(self, done, total=None):
        self.progress.append((done, total))

    def save_checkpoint(self, cp):
        self.checkpoint = cp

    def check_cancelled(self):
        self.checks += 1
        if self.cancel_after is not None and self.checks > self.cancel_after:
            raise TaskCancelled()

    def text(self) -> str:
        return "\n".join(m for _, m in self.logs)


class FakeClock:
    def __init__(self):
        self.now = 0.0
        self.sleeps: list[float] = []

    def sleep(self, seconds):
        self.sleeps.append(round(seconds, 2))
        self.now += seconds

    def clock(self):
        return self.now


def make_crawler(site, ctx=None, clock=None, **param_overrides):
    params = CrawlParams(**{"seed_url": "https://jobs.test/", "max_depth": 2, "max_pages": 50, **param_overrides})
    clock = clock or FakeClock()
    fetcher = HttpFetcher(
        "JobMatcherBot/1.0", timeout=5, max_bytes=100_000,
        is_url_allowed=lambda u: "jobs.test" in u, transport=httpx.MockTransport(site),
    )
    db = SessionLocal()
    crawler = Crawler(
        params, DivExtractor(), fetcher, ctx or FakeCtx(),
        save_job=lambda job: save_job(db, job), enrich_job=enrich_job,
        user_agent="JobMatcherBot/1.0", delay_seconds=1.0, max_retries=2,
        sleep=clock.sleep, clock=clock.clock,
    )
    return crawler, clock


# ------------------------------------------------------------------ the main crawl
def test_full_crawl_behaviour():
    site = FakeSite()
    ctx = FakeCtx()
    crawler, clock = make_crawler(site, ctx)
    stats = crawler.run()

    with SessionLocal() as db:
        titles = sorted(j.title for j in db.query(Job))
    assert titles == ["Data Engineer", "Flaky But Fine", "Python Developer"]

    # Fetched once each, despite #fragment / utm duplicates and the link back to "/".
    assert site.requests["jobs.test/jobs/1"] == 1
    assert site.requests["jobs.test/"] == 1
    assert site.requests["jobs.test/robots.txt"] == 1
    # robots.txt, allow-list, file-type and mailto filters.
    assert site.requests["jobs.test/private/secret"] == 0
    assert not any(k.startswith("evil.test") for k in site.requests)
    assert site.requests["jobs.test/brochure.pdf"] == 0
    # 429 retried after Retry-After; 500 retried then given up.
    assert site.requests["jobs.test/flaky"] == 2
    assert 7.0 in clock.sleeps
    assert site.requests["jobs.test/broken"] == 3  # 1 + max_retries
    # Bad pages didn't stop the crawl.
    assert stats["pages_failed"] == 2          # /broken, /redirect
    assert stats["jobs_invalid"] == 1          # /bad-job
    assert stats["errors"]["extractor error"] == 1
    assert stats["jobs_created"] == 3
    assert "Failed https://jobs.test/redirect: redirect to disallowed URL" in ctx.text()
    # Enrichment ran: skills split from the description, experience found.
    with SessionLocal() as db:
        de = db.query(Job).filter_by(title="Data Engineer").one()
    assert de.required_skills == ["SQL", "Apache Spark"]
    assert de.min_experience_years == 3


def test_depth_limit():
    site = FakeSite()
    crawler, _ = make_crawler(site, max_depth=1)
    crawler.run()
    assert site.requests["jobs.test/page2"] == 1   # depth 1
    assert site.requests["jobs.test/jobs/2"] == 0  # depth 2: not followed


def test_max_pages_limit():
    site = FakeSite()
    ctx = FakeCtx()
    crawler, _ = make_crawler(site, ctx, max_pages=3)
    stats = crawler.run()
    assert stats["pages_fetched"] + stats["pages_failed"] == 3
    assert "Reached max_pages=3" in ctx.text()


def test_rate_limit_respects_crawl_delay():
    crawler, clock = make_crawler(FakeSite(), max_pages=3)
    crawler.run()
    # robots.txt asks for 2s, more than our 1s default -> waits of 2s between page requests.
    assert clock.sleeps.count(2.0) >= 2
    assert all(s >= 2.0 for s in clock.sleeps if s < 7)


# ------------------------------------------------------------------ robots.txt variants
def test_robots_404_means_allow_all():
    site = FakeSite(robots_status=404)
    make_crawler(site, max_pages=20)[0].run()
    assert site.requests["jobs.test/private/secret"] == 1


def test_robots_5xx_means_disallow_all():
    site = FakeSite(robots_status=503)
    ctx = FakeCtx()
    stats = make_crawler(site, ctx)[0].run()
    assert stats["pages_fetched"] == 0 and stats["blocked_by_robots"] == 1
    assert site.requests["jobs.test/"] == 0


# ------------------------------------------------------------------ failures
def test_timeouts_are_retried_then_reported():
    site = FakeSite(pages={"/robots.txt": "", "/": html('<a href="/timeout">t</a>')})
    ctx = FakeCtx()
    stats = make_crawler(site, ctx)[0].run()
    assert site.requests["jobs.test/timeout"] == 3
    assert stats["pages_failed"] == 1 and "timeout" in ctx.text()


def test_response_size_cap():
    big = html("x" * 200_000)
    site = FakeSite(pages={"/robots.txt": "", "/": big})
    ctx = FakeCtx()
    stats = make_crawler(site, ctx)[0].run()
    assert stats["pages_failed"] == 1 and "larger than" in ctx.text()


# ------------------------------------------------------------------ cancel & resume
def test_cancel_stops_between_pages():
    ctx = FakeCtx(cancel_after=2)
    crawler, _ = make_crawler(FakeSite(), ctx)
    with pytest.raises(TaskCancelled):
        crawler.run()
    assert crawler.stats.pages_fetched + crawler.stats.pages_failed == 2


def test_resume_from_checkpoint_does_not_refetch():
    site = FakeSite()
    first_ctx = FakeCtx()
    first, _ = make_crawler(site, first_ctx, max_pages=5)  # checkpoint is written after page 5
    first.run()
    assert first_ctx.checkpoint["queue"]
    before = Counter(site.requests)

    second_ctx = FakeCtx(checkpoint=first_ctx.checkpoint)
    second, _ = make_crawler(site, second_ctx, max_pages=50)
    stats = second.run()
    assert "Resuming crawl" in second_ctx.text()
    assert site.requests["jobs.test/"] == before["jobs.test/"] == 1   # seed not fetched again
    assert stats["pages_fetched"] > first.stats.pages_fetched


# ------------------------------------------------------------------ params validation (SSRF guard)
def test_crawl_params_allow_list():
    with pytest.raises(ValidationError, match="allow-list"):
        CrawlParams(seed_url="http://169.254.169.254/latest/meta-data")
    with pytest.raises(ValidationError, match="allow-list"):
        CrawlParams(seed_url="https://jobs.test/", allowed_domains=["*"])
    with pytest.raises(ValidationError, match="not in allowed_domains"):
        CrawlParams(seed_url="https://jobs.test/", allowed_domains=["partner.test"])
    ok = CrawlParams(seed_url="https://sub.jobs.test/x")
    assert ok.allowed_domains == ["sub.jobs.test"]


# ------------------------------------------------------------------ storage & enrichment
def test_save_job_upserts():
    job = JobIn(title="Dev", company="Acme", source="s", apply_url="https://jobs.test/1")
    with SessionLocal() as db:
        assert save_job(db, job) == "created"
        assert save_job(db, job) == "unchanged"
        changed = job.model_copy(update={"description": "now with details"})
        assert save_job(db, changed) == "updated"
        assert db.query(Job).count() == 1


def test_enrich_job_fills_salary_skills_experience():
    out = enrich_job({
        "title": "Dev", "company": "Acme",
        "salary": "$90k - $120k per year",
        "required_skills": ["ReactJS"],
        "description": "We use TypeScript.\nNice to have: Docker\nAt least 4 years experience",
    })
    assert (out["salary_min"], out["salary_max"], out["salary_currency"]) == (90000, 120000, "USD")
    assert out["required_skills"] == ["React", "TypeScript"]
    assert out["nice_to_have_skills"] == ["Docker"]
    assert out["min_experience_years"] == 4


def test_backoff_and_retry_after_parsing():
    assert 1.0 <= backoff_delay(0) <= 1.5 and 4.0 <= backoff_delay(2) <= 6.0
    assert retry_after_seconds("12") == 12
    assert retry_after_seconds("garbage") is None
