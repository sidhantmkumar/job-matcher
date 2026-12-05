"""DevBoard - our own mock job board (mock_site/), rendered entirely by JavaScript.

Served by the `mock-site` container (http://mock-site/ inside docker compose,
http://localhost:8080/ from your machine).

Site shape (after JavaScript runs):
    index.html?page=N   listing: article.job-card > a.job-link, plus nav a.next
    job.html?id=N       detail:  article.job-detail with title, company, location, type,
                        salary, posted date, ul.tags, div.description, a.apply

A plain HTTP fetch returns only "Loading jobs..." - the crawler detects that and renders
the page in headless Chromium. needs_browser=True skips the wasted HTTP attempt.
"""
from urllib.parse import urljoin

from app.extractors.base import ExtractResult, Extractor, Page
from app.extractors.html_utils import block_text, soup_of, text_of


class DevBoardExtractor(Extractor):
    name = "devboard"
    domains = ("mock-site", "localhost", "127.0.0.1")
    needs_browser = True

    def extract(self, page: Page) -> ExtractResult:
        soup = soup_of(page.html)

        detail = soup.select_one("article.job-detail")
        if detail is not None:
            apply = detail.select_one("a.apply")
            job = {
                "title": text_of(detail.select_one(".job-title")),
                "company": text_of(detail.select_one(".company")),
                "location": text_of(detail.select_one(".location")),
                "job_type": text_of(detail.select_one(".job-type")),
                "salary": text_of(detail.select_one(".salary")),
                "posted_date": text_of(detail.select_one(".posted"), strip_label="Posted:"),
                "required_skills": [t.get_text(strip=True) for t in detail.select("ul.tags li")],
                "description": block_text(detail.select_one(".description")),
                "apply_url": urljoin(page.url, apply["href"]) if apply else page.url,
            }
            return ExtractResult(jobs=[job])

        # Listing page: job detail links + "next page" (not "previous": BFS reaches it anyway,
        # and index.html?page=1 would just duplicate the seed "/").
        links = [a["href"] for a in soup.select("article.job-card a.job-link[href]")]
        links += [a["href"] for a in soup.select("nav.pagination a.next[href]")]
        return ExtractResult(links=[urljoin(page.url, href) for href in links])
