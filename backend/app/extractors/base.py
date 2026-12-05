"""Extractor plug-in interface.

An extractor knows ONE website: which links on a page are worth following, and how to turn
a page into job records. The crawler (fetching, robots.txt, retries, rate limits, de-dup)
is shared and never changes when a site is added.

Adding a site = one new file in app/extractors/sites/ containing a subclass of Extractor.
It is discovered automatically (see registry.py).
"""
from abc import ABC, abstractmethod
from dataclasses import dataclass, field


@dataclass
class Page:
    url: str                 # final URL after redirects, normalised
    html: str
    status: int
    depth: int
    fetched_with: str = "http"  # "http" or "browser"


@dataclass
class ExtractResult:
    jobs: list[dict] = field(default_factory=list)   # raw job dicts; validated by JobIn later
    links: list[str] = field(default_factory=list)   # absolute or relative; crawler normalises/filters


class Extractor(ABC):
    #: unique id used in the API ("extractor": "fake_python_jobs")
    name: str = ""
    #: domains this extractor handles; used to auto-pick an extractor from the seed URL
    domains: tuple[str, ...] = ()
    #: True if this site's pages need JavaScript rendering (headless browser)
    needs_browser: bool = False

    def wants_browser(self, url: str) -> bool:
        """Override for sites where only some pages need JavaScript."""
        return self.needs_browser

    @abstractmethod
    def extract(self, page: Page) -> ExtractResult:
        """Return jobs found on this page and links to follow. Raising is allowed:
        the crawler logs the error and moves on to the next page."""
