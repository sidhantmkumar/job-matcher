"""Plain-HTTP fetching with safe redirects and a response size cap.

Fetchers do ONE attempt. Retries, rate limiting and robots.txt are layered on top by the
crawler, so the same policies also apply to the headless-browser fetcher.
"""
from dataclasses import dataclass, field
from typing import Callable, Protocol
from urllib.parse import urljoin

import httpx

from app.normalize import normalize_url

MAX_REDIRECTS = 5


@dataclass
class FetchResponse:
    url: str                  # final URL after redirects (normalised)
    status: int
    text: str = ""
    content_type: str = ""
    headers: dict = field(default_factory=dict)
    redirects: list[str] = field(default_factory=list)
    fetched_with: str = "http"


class FetchError(Exception):
    """Fetch could not complete. `retryable` = worth trying again (timeouts, connection resets)."""

    def __init__(self, url: str, reason: str, retryable: bool):
        super().__init__(f"{reason} ({url})")
        self.url, self.reason, self.retryable = url, reason, retryable


class Fetcher(Protocol):
    def fetch(self, url: str) -> FetchResponse: ...


class HttpFetcher:
    """httpx-based fetcher. Redirects are followed by hand so every hop is checked
    against the allow-list (an allowed site must not be able to redirect us into the
    internal network)."""

    def __init__(
        self,
        user_agent: str,
        timeout: float,
        max_bytes: int,
        is_url_allowed: Callable[[str], bool] = lambda url: True,
        transport: httpx.BaseTransport | None = None,  # tests inject httpx.MockTransport
    ):
        self.max_bytes = max_bytes
        self.is_url_allowed = is_url_allowed
        self.client = httpx.Client(
            headers={"User-Agent": user_agent, "Accept": "text/html,application/xhtml+xml,*/*;q=0.8"},
            timeout=timeout,
            follow_redirects=False,
            transport=transport,
        )

    def close(self) -> None:
        self.client.close()

    def fetch(self, url: str) -> FetchResponse:
        redirects: list[str] = []
        current = url
        for _ in range(MAX_REDIRECTS + 1):
            try:
                with self.client.stream("GET", current) as resp:
                    if resp.is_redirect and "location" in resp.headers:
                        target = normalize_url(urljoin(current, resp.headers["location"]))
                        if not self.is_url_allowed(target):
                            raise FetchError(current, f"redirect to disallowed URL {target}", retryable=False)
                        redirects.append(current)
                        current = target
                        continue
                    body = self._read_capped(resp, current)
                    return FetchResponse(
                        url=normalize_url(current),
                        status=resp.status_code,
                        text=body.decode(resp.encoding or "utf-8", errors="replace"),
                        content_type=resp.headers.get("content-type", ""),
                        headers=dict(resp.headers),
                        redirects=redirects,
                    )
            except httpx.TimeoutException as exc:
                raise FetchError(current, f"timeout: {type(exc).__name__}", retryable=True) from exc
            except httpx.TransportError as exc:  # connection refused/reset, DNS failure...
                raise FetchError(current, f"network error: {type(exc).__name__}: {exc}", retryable=True) from exc
        raise FetchError(url, f"too many redirects (> {MAX_REDIRECTS})", retryable=False)

    def _read_capped(self, resp: httpx.Response, url: str) -> bytes:
        chunks, size = [], 0
        for chunk in resp.iter_bytes():
            size += len(chunk)
            if size > self.max_bytes:
                raise FetchError(url, f"response larger than {self.max_bytes} bytes", retryable=False)
            chunks.append(chunk)
        return b"".join(chunks)
