"""Headless-browser fetcher (Playwright + Chromium) for pages that need JavaScript.

Same interface as HttpFetcher (one attempt, returns FetchResponse), so the crawler's
retries, rate limiting and robots.txt checks apply unchanged.

Started lazily - only when the first JavaScript page is met - because launching Chromium
costs ~1s and ~150 MB of RAM that most crawls never need.
"""
import logging
from collections.abc import Callable

from app.crawler.fetcher import FetchError, FetchResponse
from app.normalize import normalize_url

log = logging.getLogger(__name__)

# Resource types the page doesn't need for its text: skipping them makes rendering faster.
_SKIP_RESOURCES = {"image", "media", "font", "stylesheet"}


class BrowserFetcher:
    def __init__(self, user_agent: str, timeout_seconds: float, is_url_allowed: Callable[[str], bool],
                 max_bytes: int, settle_selector: str | None = None):
        from playwright.sync_api import sync_playwright  # imported here: optional dependency

        self.timeout_ms = int(timeout_seconds * 1000)
        self.is_url_allowed = is_url_allowed
        self.max_bytes = max_bytes
        self.settle_selector = settle_selector
        self.blocked_requests = 0
        self._pw = sync_playwright().start()
        try:
            self._browser = self._pw.chromium.launch(headless=True)
        except Exception:
            self._pw.stop()
            raise
        self._context = self._browser.new_context(user_agent=user_agent, java_script_enabled=True)
        self._context.route("**/*", self._route)

    @classmethod
    def create(cls, settings, is_allowed: Callable[[str], bool]) -> "BrowserFetcher | None":
        try:
            return cls(settings.crawler_user_agent, settings.crawler_timeout_seconds, is_allowed,
                       settings.crawler_max_page_bytes)
        except Exception as exc:  # noqa: BLE001 - playwright missing or Chromium not installed
            log.warning("Headless browser unavailable: %s", exc)
            return None

    def _route(self, route) -> None:
        """Every request the page makes (scripts, XHR, iframes...) passes through here.
        JavaScript could otherwise make the browser call internal services (SSRF)."""
        request = route.request
        if not request.url.startswith(("http://", "https://")) or not self.is_url_allowed(request.url):
            self.blocked_requests += 1
            route.abort()
        elif request.resource_type in _SKIP_RESOURCES:
            route.abort()
        else:
            route.continue_()

    def fetch(self, url: str) -> FetchResponse:
        from playwright.sync_api import Error as PlaywrightError
        from playwright.sync_api import TimeoutError as PlaywrightTimeout

        page = self._context.new_page()
        try:
            response = page.goto(url, wait_until="networkidle", timeout=self.timeout_ms)
            if response is None:
                raise FetchError(url, "browser got no response", retryable=True)
            if self.settle_selector:
                try:
                    page.wait_for_selector(self.settle_selector, timeout=self.timeout_ms // 3)
                except PlaywrightTimeout:
                    pass  # page may legitimately have nothing to show; extractor decides
            html = page.content()
            if len(html.encode()) > self.max_bytes:
                raise FetchError(url, f"rendered page larger than {self.max_bytes} bytes", retryable=False)
            redirects = []
            req = response.request.redirected_from
            while req is not None:
                redirects.append(normalize_url(req.url))
                req = req.redirected_from
            return FetchResponse(
                url=normalize_url(page.url),
                status=response.status,
                text=html,
                content_type="text/html",
                headers={k.lower(): v for k, v in response.headers.items()},
                redirects=redirects,
                fetched_with="browser",
            )
        except PlaywrightTimeout as exc:
            raise FetchError(url, "browser timeout", retryable=True) from exc
        except PlaywrightError as exc:
            # e.g. navigation aborted because our router blocked a redirect to a disallowed host
            raise FetchError(url, f"browser error: {str(exc).splitlines()[0]}", retryable=False) from exc
        finally:
            page.close()

    def close(self) -> None:
        for closer in (self._context.close, self._browser.close, self._pw.stop):
            try:
                closer()
            except Exception:  # noqa: BLE001
                pass
