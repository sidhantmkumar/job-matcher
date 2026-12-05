# Job–Candidate Matching Platform

Crawls job postings, reads resume PDFs (OCR for scanned ones) and matches every candidate to every
job with a **0–100 score you can explain**: which skills match, which are missing, and why.
Crawling, parsing and matching run as background tasks; you watch their progress live, browse the
results, and export everything as CSV or JSON.

**Stack:** Python 3.12, FastAPI, SQLAlchemy, PostgreSQL, a database-backed task queue, Playwright
(headless Chromium), PyMuPDF + Tesseract OCR, and a plain HTML/JS UI served by nginx.

---

## Setup (3 commands)

You need Docker (Docker Desktop on Windows/Mac). From a terminal:

```bash
git clone https://github.com/sidhantmkumar/job-matcher.git && cd job-matcher
cp .env.example .env
docker compose up --build
```

`cp` also works in Windows PowerShell. The first build takes 10–15 minutes: it downloads a ~750 MB
base image with Chromium, and the final image is ~3.9 GB. Then open:

| What | URL |
|---|---|
| **Web UI** | http://localhost:3000 |
| API docs (OpenAPI / Swagger) | http://localhost:8000/docs |
| DevBoard, our JavaScript demo job board | http://localhost:8080 |

**Demo logins** (from `.env`; change them for real use): admin `admin@example.com` / `admin123`,
recruiter `recruiter@example.com` / `recruiter123`. Candidates sign up on the login page.

> **Keys:** `.env.example` works as it is, for a demo. For anything real, put a new
> `PII_ENCRYPTION_KEY` and `SECRET_KEY` in `.env` (the one-line command to generate them is in
> `.env.example`). Changing them later makes stored contact details unreadable. With the demo keys, the
> API log says so at start-up (`PII_ENCRYPTION_KEY is not a valid Fernet key ...`).

### Try it (the demo path)
1. **Tasks → New crawl:**
   - Static site: seed `https://realpython.github.io/fake-jobs/` (needs internet), max depth 1, **max pages 120** (the form's default of 30 stops before all 100 jobs).
   - Dynamic site: seed `http://mock-site/` with **max depth 6** and **max pages 120**. Its job list is paginated, and each "next page" is one level deeper.

   Watch the progress bar and the live log.
2. **Upload:** drop the PDFs from `samples/resumes/`. The two `*_scanned.pdf` files go through OCR, and the three `bad_*.pdf` files are rejected with a reason.
3. **Candidates → a name:** their best-fit jobs, with matched and missing skills. Then open a job: its best-fit candidates.
4. **Export:** CSV/JSON buttons on the *Jobs* and *Candidates* pages. *Candidates* also has a "Match table (top 10 per candidate)" button.

Matching runs automatically after every crawl and upload: you never start it by hand.

---

## What's done and what's not

### Done (everything the brief marks "Must", plus extras)
| Brief | Where |
|---|---|
| Crawl and resume tasks via API and UI; worker with queued → running → completed / failed / cancelled, progress, timestamped logs | `backend/app/tasks/`, `worker.py`, UI *Tasks* |
| Breadth-first crawler: `max_depth`, `max_pages`, domain allow-list, URL normalisation, each URL once, robots.txt (RFC 9309), per-domain rate limit, retries with backoff + `Retry-After`; one bad page never stops a crawl | `backend/app/crawler/` |
| Plug-in extractors (one file per site); plain HTTP by default, headless Chromium only when a page needs JavaScript (detected automatically) | `backend/app/extractors/sites/` |
| Resume upload (one or many, ≤ 20 MB, real-PDF check); name, contact, title, skills, years, education, summary; two-column layouts and tables; OCR for scanned PDFs; clear errors for encrypted/corrupt files | `backend/app/resumes/` |
| Skills from job ads **and** resumes, with synonyms and spellings ("JS" = JavaScript, "ReactJS" = React, "k8s" = Kubernetes) via our own ~200-skill taxonomy | `backend/app/skills/taxonomy.toml` |
| Every candidate × every job scored 0–100; top 10 jobs per candidate and top 10 candidates per job, with matched and missing skills and the reason | `backend/app/matching/` |
| REST API with OpenAPI docs, search, `/candidates/{id}/matches`, `/jobs/{id}/matches`, CSV/JSON export | http://localhost:8000/docs |
| UI: task list with live progress and logs, searchable job and candidate tables, candidate page and job page | `ui/public/` |
| Pydantic validation and normalisation: ISO dates, numbers as numbers, absolute URLs, no duplicates | `backend/app/schemas.py`, `normalize.py` |
| Offline tests for extractors, parsing, skill normalisation and scoring, using saved HTML/PDF files | `backend/tests/` (176 tests) |
| `samples/`: jobs, parsed candidates, top-10 match table | `samples/` |

**"Could" extras done:**
- adjustable scoring weights in the UI (sliders, scored on the fly)
- automatic re-matching when jobs or resumes change, with ▲/▼ score changes
- resuming a stopped or crashed crawl (checkpoint + heartbeat)

**Our own extras:**
- login with admin / recruiter / candidate roles
- encrypted email and phone, masked logs, an audit log, a right-to-be-forgotten delete, and a retention purge
- resume versions with rollback
- candidate self-service (`/me`)
- an offline evaluation (`make eval`)

### Not done
- **Semantic matching with embeddings** ("Could"). Left out on purpose: scores must stay explainable skill by skill, and it would need a model download. See [design decisions](#design-decisions).
- **CI pipeline** ("Could"): planned as a GitHub Actions file.
- **Database migrations:** tables are created with `create_all`. Fine for a new schema; a real deployment would use Alembic.
- **Skill levels:** "5 years of Python" and "used Python once" count the same.

---

## How matching works

Each candidate × job pair gets four "fits" from 0 to 1:

```
score = 70 × required fit + 15 × nice-to-have fit + 10 × experience fit + 5 × location fit
```

| Part | Rule |
|---|---|
| **Required skills (70)** | share of the job's required skills the candidate has: 3 of 4 → 0.75 |
| **Nice-to-have (15)** | the same, for the nice-to-have list |
| **Experience (10)** | `min(1, candidate years / job minimum)`; no minimum stated → 1; unknown years → 0 |
| **Location (5)** | remote job or same city → 1; job location unknown → 0.5; otherwise 0 |

The details that matter:
- **Skills are compared after normalisation.** Every skill on both sides goes through the taxonomy first, so "ReactJS", "react.js" and "React" are one skill.
- **Implied skills count 75%.** A candidate with Django but without Python gets 0.75 credit for a required Python, shown as **"Python (implied by Django)"**. Implications go one way only.
- **Empty lists move their weight.** A job with no nice-to-have list moves those 15 points to required, so a perfect candidate can still reach 100. A job with no skills at all gives 0 skill points and says so.
- **The explanation is built from the same numbers as the score,** so they can never disagree. For example: *"Score 97.4/100. Has 5 of 5 required skills (Django, Python, PostgreSQL, REST API, Git). Has 1 of 1 nice-to-have skills (Docker). Experience: 3.7 years vs 5 required. Location: same city."*
- **Scores are stored and stay current.** Every pair is stored, with a breakdown and the previous score. A crawl or upload re-scores only what changed, so "top 10" is a simple sorted query, and a new resume shows "▲ from 62.0".
- **Custom weights don't overwrite anything.** The UI sliders call the same pure `score_match()` function on the fly, so stored scores and score history are never changed by an experiment.

How skills are found in a job ad: the text is read line by line.
- Lines under *Requirements* are required, and lines under *Nice to have / Preferred / Bonus* are nice-to-have.
- "X is a plus" makes just that sentence nice-to-have.
- Anything under *Benefits/Perks* is ignored, and so is "No PHP needed".
- Short ambiguous words (Go, R, C, Excel, Spring, Helm) only count when written the right way and in a list-like context. So "you will excel at", "ready to go" and "in spring" don't become skills.

---

## Hand check: 5 candidates' top 3 jobs

One candidate per resume layout, plus the hardest case (a junior). Data: `samples/match_table.md`,
166 jobs. Judged by reading each resume and each job ad.

| Candidate (resume) | Top 3 jobs (score) | Makes sense? |
|---|---|---|
| **Stacie Curtis**, Backend Developer, Python/Django, 3.7 yrs, London (one column) | Senior Python Developer, London (97.4) · Senior Python Developer, Delhi (95.0) · Senior Python Developer, London (94.2) | **Yes.** Exactly her stack: all required skills matched, and both London jobs are in her city. Ranks 4–6 are the other Python backend jobs. The only debatable point: #1 asks for 5 years and she has 3.7, which costs just 2.6 points. |
| **Brian Harvey**, Senior Frontend Engineer, React/TypeScript, 5 yrs, Chennai (two columns) | Senior Frontend Developer, Chennai (95.0) · Senior Frontend Developer, Delhi (95.0) · Frontend Engineer (React), Berlin (90.0) | **Yes.** All required skills matched, enough experience, and #1 is in his city. All 6 frontend jobs come before the first full-stack job (53.8), which is the right order. |
| **Drew Morar**, Senior Data Engineer, Spark/Airflow/Kafka, 5.9 yrs, Berlin (skills in a table) | Data Engineer, Remote (96.2) · Senior Data Engineer, Chennai (95.0) · Data Engineer, Berlin (95.0) | **Yes.** All six data-engineering jobs fill ranks 1–6; the next job (BI Analyst) scores only 47.5. The table layout was read correctly. |
| **Anamika Terry**, Senior Java Developer, Spring Boot/Microservices, 5.5 yrs, Delhi (**scanned, OCR**) | Senior Java Engineer, Remote (100) · Java Backend Developer, Remote (92.5) · Senior Java Engineer, Berlin (90.0) | **Yes.** All required skills matched; OCR read the scanned resume completely. **This check found a bug** (fixed): before, two non-tech jobs ("Chemist, analytical", "Print production planner") scored 73.8 at ranks 7–8, because their filler text says "spring" (the season), which was read as the Spring framework. Spring is now matched only when written "Spring". |
| **Vasatika Matthews**, Junior Data Analyst, Excel/SQL/Power BI, 0 yrs, Toronto (**scanned, OCR**) | Business Intelligence Analyst, Remote (72.5) · Business Intelligence Analyst, Chennai (67.5) · Senior Product Analyst, Chennai (60.0) | **Partly.** The right kind of job, and the scores are honestly lower (she lacks Tableau, which all three require). But **the seniority is wrong**: #1 asks for 4 years and #3 for 5. "Product Analyst" (2 years) ties at 60.0 and lands at #5. Someone with 0 years gets 0 experience points from *any* job with a minimum, so a 5-year job and a 2-year job look the same to the formula. A recruiter would put the 2-year job first. |

**Conclusion:** 4 of 5 are clearly right, and 1 is the right kind of job at the wrong seniority. The
weak spot is the experience part. It's only 10 points, and for a junior it can't tell "a bit short"
from "far too junior". A possible next step (not done, to avoid tuning to five examples) would be a
stronger penalty when years are far below the minimum. The [evaluation](#evaluation-make-eval)
found the same thing.

---

## Evaluation (`make eval`)

`python scripts/eval.py` (or `make eval`) runs offline in ~3 seconds, using the same functions as the
app. Full report: [`eval/REPORT.md`](eval/REPORT.md). What each number means: [`eval/README.md`](eval/README.md).

| What | Result |
|---|---|
| Resume parsing, 12 PDFs, 4 layouts (2 scanned) | 84/84 fields correct; skills recall 100%, precision 94.2% (the "extra" skills are really in the resume text) |
| Skills from 20 hand-written ads, each with a trap | precision 100%, recall 94.7%, F1 97.3% (95.8% before fixing what it found) |
| Skills from the 66 DevBoard ads | F1 99.3% |
| Ranking, 12 candidates × 66 jobs, hand labels by role family | Precision@3 97.2%, NDCG@10 0.949 (random order: 8.7%, 0.148) |

**To be honest about it:**
- **Most of this data is generated, so these are best cases.**
- **The labels were written by me** (with an AI assistant), not by independent recruiters.
- **On this clean data, plain skill overlap ranks almost as well as the full formula** (NDCG 0.936 vs 0.949). The formula's value is mainly its explanations, the required vs nice-to-have split, and experience and location.

**Why not RAGAS:** nothing here is generated by an LLM. Precision/recall and NDCG are the standard
metrics for extraction and ranking.

---

## Design decisions

Every decision, with the alternatives and trade-offs, is in [`docs/DECISIONS.md`](docs/DECISIONS.md)
(steps 1–13). The main ones:

| Decision | Why | Main alternative |
|---|---|---|
| **A formula, not embeddings or an LLM** | Every point traces back to one rule, so the explanation can't disagree with the score; it's deterministic and needs no model download; resumes never leave the server | Embeddings (catch paraphrases, but "why 0.73?") or an LLM judge (slow, not deterministic, sends personal data out) |
| **Our own skill taxonomy (TOML) instead of ESCO** | ~200 tech skills with the synonyms, ambiguous-word rules and implications ("Django → Python") the matcher needs; easy to read and extend | ESCO: 13,000+ skills, mostly not tech, and no aliases like "k8s" |
| **The database as the task queue** (atomic claim with `UPDATE ... WHERE status='queued'`) | No Redis/Celery to run or explain; tasks, progress and logs live in one place and survive restarts | Celery + Redis: proven at scale, but two more services |
| **Plain HTTP first, headless Chromium only when needed** | Chromium is 10–50× slower and heavier. Extractors can say they need it, and a page that is only a JavaScript shell is detected and re-fetched in the browser | Always use the browser (simple, slow) |
| **Our own JavaScript job board (DevBoard) as the dynamic site** | Legal, stable on demo day, and offline; realistic ads with messy spellings and dates to test normalisation | Scraping a real company's JavaScript site (terms of service, it can change at any time) |
| **PyMuPDF + Tesseract CLI** | One fast library for validating, text with positions and font sizes (needed for two-column layouts and names), and rendering pages for OCR; Tesseract is called directly, with no extra Python package | pdfplumber/pdfminer (slower, and needs another native package to render pages for OCR); pytesseract (needs Pillow and only wraps the same CLI) |
| **Two-column resumes: find the gutter geometrically** | Reads the left column, then the right, instead of mixing lines across columns | Reading lines in page order (mixes the columns) |
| **Store every score, with the previous one** | "Top 10" is a sorted query; score changes (▲/▼) can be shown | Computing on every request (no history, repeated work) |
| **Plain HTML + ES modules, no build step** | Every line runs as written; Node isn't needed | React + Vite |
| **Same origin: nginx serves the UI and forwards `/api`** | No CORS setup, and the login token never goes to another host | A separate API origin with CORS |
| **Postgres advisory lock around table creation** | api and worker start together; without the lock, 5 of 6 parallel starts crashed in a test | Only the api creates tables |

---

## Privacy and security

The resumes contain personal data, so we treat it carefully even though all the sample people are
fake.
- **Encrypted at rest.** Email and phone are stored with Fernet (AES) encryption. A keyed hash (HMAC) finds duplicate candidates by email without storing the email in clear.
- **Masked everywhere by default.** Logs, lists and exports show `a***@example.com`. Only an admin can export real contact details, and that action is audit-logged.
- **Roles.**
  - **Admin:** everything, including deletes and the audit log.
  - **Recruiter:** crawls, uploads, browsing, exports with contact details masked.
  - **Candidate:** only their own profile, matches and resume versions.

  The API enforces this; the UI only hides buttons.
- **Audit log** for viewing a candidate's details, exports, deletes and purges.
- **Right to be forgotten.** `DELETE /candidates/{id}` (admin) or `DELETE /me` (the candidate) removes the files, versions, matches and login.
- **Retention.** Raw PDFs are deleted after 90 days (`RAW_PDF_RETENTION_DAYS`, run hourly by the worker); the parsed data stays.
- **Uploads.** Size limit, PDF magic-byte check, encrypted/damaged files rejected, random stored file names.
- **Crawler safety.** Domain allow-list checked on every URL and every redirect, which stops SSRF into internal services. robots.txt is obeyed, and the browser blocks requests to other domains.
- **The web side.**
  - Passwords are hashed with scrypt, and logins are locked after repeated failures.
  - Scraped text is never inserted as HTML, and a strict Content-Security-Policy is set.
  - CSV cells are protected against formula injection.

---

## Known limitations

- **The data is mostly generated.** Our resumes are machine-made, a best case for a rule-based parser; real resumes with unusual layouts will parse worse. Fake Python Jobs descriptions are filler text, so most of those jobs have no skills, and they correctly score low.
- **Experience is a weak signal.** It's only 10 points, and juniors get 0 for any job with a minimum (see the hand check).
- **Skills are present or absent.** There's no skill level, and free-text phrasing like "I write Go every day" or "run load tests" can be missed. Tools missing from the taxonomy (e.g. ArgoCD, Entity Framework) aren't recognised.
- **Location compares city names, not distance.** Noida and Delhi don't match.
- **Crawl depth counts pagination too.** A paginated site needs `max_depth` of at least its number of list pages.
- **Scale.** The database-polling queue suits a few workers, not hundreds. Scoring every pair in Python is fine for thousands of pairs, but millions would need pre-filtering. Search uses `LIKE`, with no full-text index.
- **No migrations.** Tables are created with `create_all`.
- **The login-lockout counter is in memory, per process.** It resets on restart.
- **The login token is kept in `sessionStorage`.** Page scripts could read it; the CSP and the no-`innerHTML` rule are what protect it.
- **Task history keeps upload file names.** After a candidate is deleted, old resume-task logs can still show the original file name, which often contains the person's name.
- **The Docker image is ~3.9 GB** (Chromium + Tesseract).
- **PyMuPDF is AGPL-licensed.**

---

## Running tests and tools

Repo root, with Python 3.12 (Windows: use `.venv\Scripts\python.exe`):

```bash
python -m venv .venv && .venv/bin/pip install -r backend/requirements-dev.txt
cd backend && ../.venv/bin/python -m pytest -q      # 176 offline tests, no internet needed
python scripts/eval.py                               # evaluation report -> eval/REPORT.md
python scripts/export_samples.py                     # regenerate samples/ (stack must be running)
```

**Without Docker:** set no `DATABASE_URL` and it uses SQLite (`backend/data/matcher.db`). Then start the
API (`uvicorn app.main:app --app-dir backend`), the worker (`PYTHONPATH=backend python -m app.worker`)
and the UI (`python scripts/dev_ui.py`, port 3000).

## Project layout

```
backend/app/     FastAPI app: routers/, tasks/ (queue), crawler/, extractors/sites/, resumes/,
                 skills/ (taxonomy.toml), matching/, schemas.py, models.py, crypto.py
backend/tests/   176 offline tests with saved HTML and PDF fixtures
ui/public/       plain HTML/JS UI (nginx on :3000)
mock_site/       DevBoard, the JavaScript job board (nginx on :8080)
scripts/         eval.py, export_samples.py, data generators, dev UI server
eval/            labelled data and the evaluation report
samples/         sample resumes and exported outputs
docs/            DECISIONS.md (every decision: what, why, alternatives, what was verified)
```

More: [`DATA_SOURCES.md`](DATA_SOURCES.md) (sources, robots.txt check, how the data was generated) ·
[`AI_USAGE.md`](AI_USAGE.md) (AI tools used and for what).

## Time spent

**About 20–30 hours** (my own estimate), spread over 15 build steps (the design decisions
of each are in [`docs/DECISIONS.md`](docs/DECISIONS.md)). That covers planning, building with an AI assistant (see
[`AI_USAGE.md`](AI_USAGE.md)), reading and testing every change, Docker setup, the evaluation, and
the documentation. The demo video is not included.
