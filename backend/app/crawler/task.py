"""The 'crawl' background task: wires settings, extractor, fetchers and storage into the Crawler."""
from app.config import get_settings
from app.crawler.domains import allowed_by, host_of
from app.crawler.engine import Crawler
from app.crawler.fetcher import HttpFetcher
from app.db import SessionLocal
from app.extractors.registry import get_extractor
from app.jobs.enrich import enrich_job
from app.jobs.store import upsert_job
from app.matching.engine import enqueue_match
from app.models import TaskType
from app.schemas import CrawlParams
from app.tasks.registry import task_handler


def make_browser_fetcher(settings, is_allowed):
    """Headless Chromium via Playwright, or None if Playwright/Chromium isn't installed."""
    try:
        from app.crawler.browser import BrowserFetcher
    except ImportError:
        return None
    return BrowserFetcher.create(settings, is_allowed)


@task_handler(TaskType.crawl)
def run_crawl(ctx) -> dict:
    settings = get_settings()
    params = CrawlParams(**ctx.params)  # re-validated: the allow-list may have changed since queuing
    extractor = get_extractor(params.extractor, params.seed_url)

    def is_allowed(url: str) -> bool:
        return allowed_by(host_of(url), params.allowed_domains)

    http = HttpFetcher(
        user_agent=settings.crawler_user_agent,
        timeout=settings.crawler_timeout_seconds,
        max_bytes=settings.crawler_max_page_bytes,
        is_url_allowed=is_allowed,
    )
    db = SessionLocal()
    resumed = bool(ctx.checkpoint)  # job ids saved before a crash weren't recorded -> re-score all jobs
    changed_job_ids: list[str] = []

    def save(job) -> str:
        outcome, job_id = upsert_job(db, job)
        if outcome != "unchanged":
            changed_job_ids.append(job_id)
        return outcome

    crawler = Crawler(
        params,
        extractor,
        http,
        ctx,
        save_job=save,
        enrich_job=enrich_job,
        browser_factory=lambda: make_browser_fetcher(settings, is_allowed),  # started only if needed
        user_agent=settings.crawler_user_agent,
        delay_seconds=settings.crawler_default_delay_seconds,
        max_retries=settings.crawler_max_retries,
        max_retry_wait=settings.crawler_max_retry_wait_seconds,
    )
    match_task_id = None
    try:
        result = crawler.run()
    finally:
        # Also after a cancel or failure: the jobs saved so far are real and deserve scores.
        if changed_job_ids or resumed:
            db.rollback()  # each job is committed on save; this only clears a broken transaction
            task = enqueue_match(db, job_ids=None if resumed else changed_job_ids,
                                 reason=f"crawl {ctx.task_id}")
            match_task_id = task.id
            ctx.log(f"Queued match task {task.id} for "
                    + ("all jobs (resumed crawl)" if resumed else f"{len(changed_job_ids)} new/updated job(s)"))
        crawler.close()
        http.close()
        db.close()
    return {**result, "match_task_id": match_task_id}
