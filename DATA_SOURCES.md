# Data sources

## Jobs

We crawl two sources so the demo shows both kinds of page the brief asks for: one **static**
(plain HTTP) and one **dynamic** (needs a headless browser).

### 1. Fake Python Jobs — static HTML
- **URL:** https://realpython.github.io/fake-jobs/
- **What it is:** A practice job board published by Real Python specifically for learning web scraping. It has 100 job cards, each linking to a detail page with title, company, location, posted date and a description.
- **Why we chose it:** The brief suggests it. It's public, stable, made to be scraped, and contains no real people's data.
- **robots.txt check (2026-12-04):** `https://realpython.github.io/robots.txt` returns **HTTP 404**. Under RFC 9309 a missing robots.txt (4xx) means every path may be crawled. The crawler checks this automatically on every run and logs `No robots.txt ... all paths allowed`.
- **Politeness:** 1 request per second (`CRAWLER_DEFAULT_DELAY_SECONDS`), with an honest User-Agent: `JobMatcherBot/1.0 (+educational project)`.
- **Limitation:** The descriptions are random filler text ("Professional asset web application…"), so many jobs mention few real skills. To compensate, the pipeline also takes skills from the job title ("Senior Python Developer" → Python). Most matching quality in the demo therefore comes from source 2.

### 2. DevBoard — our own JavaScript-rendered mock job board
- **Where:** `mock_site/public/`, served by the `mock-site` container (nginx). Inside Docker it's `http://mock-site/`; from your browser it's `http://localhost:8080/`.
- **What it is:** A small single-page-style site. The HTML contains only `Loading jobs…`; `app.js` fetches `data/jobs.json` and renders a paginated listing (15 per page) and a detail page per job. A plain HTTP fetch sees **no jobs**, so it needs a headless browser (Playwright + Chromium).
- **Why we built it:**
  - Scraping a real company's JavaScript site raises terms-of-service and stability issues, and could break the demo on the day.
  - Our own site is legal, deterministic and offline.
  - Its descriptions are realistic, with *Requirements*, *Nice to have* and *Benefits* sections, which makes matching meaningful.
- **Generation method:** `python scripts/generate_mock_jobs.py` writes 66 jobs to `mock_site/public/data/jobs.json`.
  - It uses a fixed random seed, so the output can be reproduced exactly.
  - Jobs are built from 11 role templates (Python backend, React frontend, data engineer, DevOps, ML, Java, Android, QA, Go…), 14 invented company names and 10 cities plus Remote.
  - The data is **deliberately messy** to exercise normalisation:
    - tag spellings vary ("ReactJS", "k8s", "Postgres", "JS")
    - dates are mixed (ISO, "March 3, 2026", "5 days ago")
    - salaries come in several formats ("$90k - $120k per year", "12-18 LPA", "EUR 55,000 - 70,000 a year", or missing)
    - nice-to-haves are sometimes written inline ("… is a plus")
- **robots.txt:** We wrote one: `Disallow: /admin/` and `Disallow: /apply.html`. The crawler obeys it.
- **Safety:** The site inserts job text with `textContent` (never `innerHTML`), and the crawler's browser blocks any request to domains outside the allow-list.

## Resumes

### Generated fake resumes (no real people)
- **Where:** `samples/resumes/` (also copied to `backend/tests/fixtures/resumes/` for the tests).
- **How:** `python scripts/generate_resumes.py`
  - **Fake people:** [Faker](https://faker.readthedocs.io/) creates names and companies, using a fixed seed so the output is reproducible.
  - **Emails:** they use `example.com` / `.org` / `.net`, domains reserved by the IANA, so no generated address can belong to a real person.
  - **PDFs:** [ReportLab](https://www.reportlab.com/) draws them.
- **Why generated:** Real resumes are personal data; we'd need consent to store and share them. Generated ones also come with **ground truth** (`ground_truth.json`: the exact name, email, skills, years… we put in), which lets us *measure* parsing accuracy instead of guessing.
- **Content:** 12 people built from 12 role profiles that mirror the job board (backend, frontend, data, DevOps, ML, analyst, Java, Android, QA, Go, full stack, junior analyst). Each has:
  - a city, a headline title and a summary
  - a skills list with messy spellings ("ReactJS", "k8s", "PySpark", "Golang")
  - 0–8 years of work history, written in three date formats (`Jan 2020`, `01/2020`, `2020`)
  - an education entry
- **Layouts (as the brief asks):**

  | Layout | Count | What makes it hard |
  |---|---|---|
  | one_column | 3 | baseline |
  | two_column | 4 | sidebar + main column; text is drawn **alternating between columns**, so naive extraction mixes them |
  | table | 3 | skills in a `Category \| Skills` table |
  | scanned | 2 | rendered to a 150-dpi grayscale image: **no text layer at all**, needs OCR |

- **Broken files for failure handling:**
  - `bad_encrypted.pdf`: password-protected (AES-256)
  - `bad_corrupt.pdf`: a valid PDF cut off after 1,500 bytes
  - `bad_not_a_pdf.pdf`: a text file renamed to `.pdf`

  All three are rejected at upload with a clear message.
- **Limitation:** We designed these layouts ourselves, so parsing them is a best case. Real resumes (designer templates, icons instead of labels, multi-page, other languages) will be parsed less accurately. See the README's known limitations.
