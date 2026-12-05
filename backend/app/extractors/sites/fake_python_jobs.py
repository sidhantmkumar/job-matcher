"""Fake Python Jobs - https://realpython.github.io/fake-jobs/  (static HTML, no JavaScript)

Site shape:
    /fake-jobs/                 listing: 100 cards, each with an "Apply" link to a detail page
    /fake-jobs/jobs/<slug>.html detail: title, company, description, location, posted date

Listing pages only give us links; detail pages give us the jobs (they have the description,
which is where skills come from). robots.txt on this host returns 404 = everything allowed.
"""
from urllib.parse import urljoin

from app.extractors.base import ExtractResult, Extractor, Page
from app.extractors.html_utils import block_text, soup_of, text_of


class FakePythonJobsExtractor(Extractor):
    name = "fake_python_jobs"
    domains = ("realpython.github.io",)
    needs_browser = False

    def extract(self, page: Page) -> ExtractResult:
        soup = soup_of(page.html)

        if "/fake-jobs/jobs/" in page.url:
            box = soup.select_one("div.box")
            if box is None:
                return ExtractResult()
            job = {
                "title": text_of(box.select_one("h1.title")),
                "company": text_of(box.select_one("h2.company")),
                "description": block_text(box.select_one("div.content > p:not([id])")),
                "location": text_of(box.select_one("#location"), strip_label="Location:"),
                "posted_date": text_of(box.select_one("#date"), strip_label="Posted:"),
                "apply_url": page.url,
            }
            return ExtractResult(jobs=[job])

        # Listing page: follow each card's "Apply" link (the "Learn" link goes off-site).
        links = []
        for card in soup.select("div.card-content"):
            for a in card.select("footer a[href]"):
                if a.get_text(strip=True).lower() == "apply":
                    links.append(urljoin(page.url, a["href"]))
        return ExtractResult(links=links)
