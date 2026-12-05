"""Extractor tests on saved HTML (tests/fixtures) - no network, no browser needed."""
from pathlib import Path

import httpx

from app.crawler.engine import Crawler, looks_like_js_shell
from app.crawler.fetcher import FetchResponse, HttpFetcher
from app.extractors.base import Page
from app.extractors.registry import all_extractors, get_extractor
from app.extractors.sites.devboard import DevBoardExtractor
from app.extractors.sites.fake_python_jobs import FakePythonJobsExtractor
from app.jobs.enrich import enrich_job
from app.schemas import CrawlParams, JobIn

FIXTURES = Path(__file__).parent / "fixtures"


def fixture(*parts) -> str:
    return (FIXTURES.joinpath(*parts)).read_text(encoding="utf-8")


# ------------------------------------------------------------------ Fake Python Jobs (static)
FPJ_INDEX = "https://realpython.github.io/fake-jobs/"
FPJ_DETAIL = "https://realpython.github.io/fake-jobs/jobs/senior-python-developer-0.html"


def test_fake_python_jobs_listing_gives_detail_links_only():
    result = FakePythonJobsExtractor().extract(Page(FPJ_INDEX, fixture("fake_python_jobs", "index.html"), 200, 0))
    assert result.jobs == []
    assert len(result.links) == 100
    assert all(link.startswith("https://realpython.github.io/fake-jobs/jobs/") for link in result.links)
    assert "https://www.realpython.com" not in result.links  # the off-site "Learn" link is ignored


def test_fake_python_jobs_detail_page():
    html = fixture("fake_python_jobs", "detail_senior-python-developer-0.html")
    [raw] = FakePythonJobsExtractor().extract(Page(FPJ_DETAIL, html, 200, 1)).jobs
    assert raw["title"] == "Senior Python Developer"
    assert raw["company"] == "Payne, Roberts and Davis"
    assert raw["location"] == "Stewartbury, AA"
    assert raw["posted_date"] == "2021-04-08"
    assert raw["description"].startswith("Professional asset web application")

    job = JobIn(**enrich_job({**raw, "source": "fake_python_jobs"}))
    assert job.posted_date.isoformat() == "2021-04-08"
    assert job.apply_url == FPJ_DETAIL
    assert {"Python", "Django", "CSS"} <= set(job.required_skills)  # title + description


# ------------------------------------------------------------------ DevBoard (JavaScript)
DB_BASE = "http://mock-site/"


def test_devboard_raw_http_is_an_empty_js_shell():
    raw = fixture("devboard", "index_raw_http.html")
    result = DevBoardExtractor().extract(Page(DB_BASE, raw, 200, 0))
    assert result.jobs == [] and result.links == []
    assert looks_like_js_shell(raw)


def test_static_page_is_not_mistaken_for_js_shell():
    assert not looks_like_js_shell(fixture("fake_python_jobs", "index.html"))


def test_devboard_rendered_listing_links_and_pagination():
    result = DevBoardExtractor().extract(Page(DB_BASE, fixture("devboard", "index_page1.html"), 200, 0, "browser"))
    detail = [l for l in result.links if "job.html?id=" in l]
    assert len(detail) == 15
    assert "http://mock-site/index.html?page=2" in result.links
    last = DevBoardExtractor().extract(Page(DB_BASE + "index.html?page=5", fixture("devboard", "index_page5.html"), 200, 1))
    assert not any("page=" in l for l in last.links)  # last page: no "next"


def test_devboard_rendered_detail():
    url = "http://mock-site/job.html?id=1"
    [raw] = DevBoardExtractor().extract(Page(url, fixture("devboard", "job_1.html"), 200, 1, "browser")).jobs
    job = JobIn(**enrich_job({**raw, "source": "devboard"}))
    assert job.title == "Backend Developer (Python)"
    assert job.company == "Northwind Labs"
    assert job.is_remote
    assert (job.salary_min, job.salary_max, job.salary_currency) == (900000, 1700000, "INR")
    assert job.posted_date.isoformat() == "2026-11-19"
    assert job.min_experience_years == 1
    assert set(job.required_skills) == {"PostgreSQL", "Django", "Python", "Git", "REST API"}
    assert job.nice_to_have_skills == ["AWS"]  # "Excel" under Benefits is ignored
    assert "Requirements" in job.description and "\n" in job.description  # structure kept


def test_devboard_other_detail_and_missing_job():
    [raw] = DevBoardExtractor().extract(Page("http://mock-site/job.html?id=7", fixture("devboard", "job_7.html"), 200, 1)).jobs
    job = JobIn(**enrich_job({**raw, "source": "devboard"}))
    assert job.title and job.company and job.required_skills
    missing = DevBoardExtractor().extract(Page("http://mock-site/job.html?id=9999", fixture("devboard", "job_missing.html"), 200, 1))
    assert missing.jobs == [] and missing.links == []


# ------------------------------------------------------------------ registry
def test_registry_discovers_site_files_and_picks_by_domain():
    assert {"fake_python_jobs", "devboard"} <= set(all_extractors())
    assert get_extractor(None, FPJ_INDEX).name == "fake_python_jobs"
    assert get_extractor(None, "http://mock-site/").name == "devboard"
    assert get_extractor("devboard", "http://localhost:8080/").name == "devboard"


# ------------------------------------------------------------------ JS auto-detection in the engine
class FakeBrowser:
    """Serves pre-rendered fixtures as if Chromium had rendered them."""

    def __init__(self):
        self.calls: list[str] = []

    def fetch(self, url):
        self.calls.append(url)
        name = "job_1.html" if "job.html" in url else "index_page5.html"
        return FetchResponse(url=url, status=200, text=fixture("devboard", name),
                             content_type="text/html", fetched_with="browser")


class Ctx:
    params, checkpoint = {}, {}

    def __init__(self):
        self.lines = []

    def log(self, m, level="INFO"):
        self.lines.append(m)

    warn = error = log

    def set_progress(self, *a, **k):
        pass

    def save_checkpoint(self, cp):
        pass

    def check_cancelled(self):
        pass


def _js_site(request: httpx.Request) -> httpx.Response:
    if request.url.path == "/robots.txt":
        return httpx.Response(404)
    return httpx.Response(200, text=fixture("devboard", "index_raw_http.html"), headers={"content-type": "text/html"})


class AutoDetectExtractor(DevBoardExtractor):
    name = "devboard_autodetect_test"
    domains = ()
    needs_browser = False  # force the "try HTTP first, detect JS" path


def _crawler(browser_factory, ctx, saved):
    http = HttpFetcher("bot", 5, 1_000_000, transport=httpx.MockTransport(_js_site))
    return Crawler(
        CrawlParams(seed_url="http://mock-site/", max_depth=1, max_pages=5), AutoDetectExtractor(), http, ctx,
        save_job=lambda j: saved.append(j) or "created", enrich_job=enrich_job,
        browser_factory=browser_factory, delay_seconds=0, sleep=lambda s: None,
    )


def test_engine_detects_js_page_and_switches_to_browser():
    browser, ctx, saved = FakeBrowser(), Ctx(), []
    stats = _crawler(lambda: browser, ctx, saved).run()
    assert any("looks JavaScript-rendered" in l for l in ctx.lines)
    # First page: HTTP then browser (counted once). After that the host is known -> browser only.
    assert stats["pages_fetched"] == stats["fetched_with_browser"] == 5
    assert len(saved) == 4  # 4 detail pages under the max_pages=5 budget


def test_engine_without_browser_degrades_gracefully():
    ctx, saved = Ctx(), []
    stats = _crawler(lambda: None, ctx, saved).run()
    assert stats["pages_fetched"] == 1 and saved == []
    assert any("no headless browser is available" in l for l in ctx.lines)
