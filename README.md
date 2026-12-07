<h1 align="center">Job Matcher</h1>

<p align="center">
  <strong>A Job–Candidate Matching Platform with explainable scores</strong>
</p>

<p align="center">
Crawls job postings from a <strong>static</strong> and a <strong>JavaScript</strong> job site, reads resume PDFs
(with <strong>OCR</strong> for scanned ones), and scores every candidate against every job from 0 to 100,
showing <strong>which skills match, which are missing, and why</strong>.
</p>

<p align="center">
<a href="https://github.com/sidhantmkumar/job-matcher/actions/workflows/ci.yml"><img src="https://github.com/sidhantmkumar/job-matcher/actions/workflows/ci.yml/badge.svg" alt="CI"></a>
<img src="https://img.shields.io/badge/Python-3.12-3776AB?logo=python&logoColor=white" alt="Python 3.12">
<img src="https://img.shields.io/badge/FastAPI-009688?logo=fastapi&logoColor=white" alt="FastAPI">
<img src="https://img.shields.io/badge/PostgreSQL-16-4169E1?logo=postgresql&logoColor=white" alt="PostgreSQL">
<img src="https://img.shields.io/badge/Docker_Compose-2496ED?logo=docker&logoColor=white" alt="Docker Compose">
<img src="https://img.shields.io/badge/Playwright-Chromium-2EAD33?logo=playwright&logoColor=white" alt="Playwright">
<img src="https://img.shields.io/badge/OCR-Tesseract-555555" alt="Tesseract OCR">
<img src="https://img.shields.io/badge/tests-176_passing-brightgreen" alt="176 tests">
</p>

<p align="center">
<a href="#getting-started"><img src="https://img.shields.io/badge/Run_it-3_commands-14b8a6?style=for-the-badge" alt="Run it"></a>
<a href="docs/DECISIONS.md"><img src="https://img.shields.io/badge/Design_Decisions-Read-black?style=for-the-badge" alt="Design decisions"></a>
<a href="eval/REPORT.md"><img src="https://img.shields.io/badge/Evaluation-Report-blue?style=for-the-badge" alt="Evaluation report"></a>
<a href="https://youtu.be/R7R6dumGwLo"><img src="https://img.shields.io/badge/Watch_Demo-Video-red?style=for-the-badge&logo=youtube&logoColor=white" alt="Demo video"></a>
</p>

---

# Demo Video

<p align="center">
<a href="https://youtu.be/R7R6dumGwLo"><img src="assets/demo_thumbnail.png" width="85%" alt="Job Matcher demo video: click to watch on YouTube"></a>
</p>

<p align="center"><em>Click the image to watch a walkthrough of the admin and candidate sides on YouTube.</em></p>

---

# Application Preview

The screenshots follow one candidate, **Anamika Terry**, through the app. Her resume is a **scanned
image** with no text in the PDF, so everything below was read with OCR.

### 1. Sign up as a candidate
If a recruiter already uploaded your resume, signing up with the same email links the account to that
profile. Otherwise you start by uploading your own resume.

<p align="center"><img src="assets/candidate_signup.png" width="70%" alt="Candidate sign-up form"></p>

### 2. Your profile, parsed from your resume
Title, city, contact details, years of experience, normalised skills, education and summary. The
**OCR** tag shows the resume was scanned.

<p align="center"><img src="assets/candidate_profile.png" width="85%" alt="Candidate profile parsed from a scanned resume"></p>

### 3. Your best-fit jobs, with the reason for every score
Matched skills, missing skills, the points for each part, and a one-line explanation built from the
same numbers. The weight sliders let you try other weightings without saving anything.

<p align="center"><img src="assets/candidate_matches.png" width="85%" alt="The candidate's best-fit jobs with explanations"></p>

### 4. Browse every job
Search by text, skill (normalised, so "k8s" finds Kubernetes), city and remote. Salaries, dates and
skills are normalised from the crawled ads.

<p align="center"><img src="assets/candidate_jobs.png" width="85%" alt="Searchable job list"></p>
<p align="center"><img src="assets/candidate_job_detail.png" width="85%" alt="Job detail with required and nice-to-have skills"></p>

### 5. Update your resume (and bad files fail with a clear message)
A new PDF becomes a new version and your matches are re-scored. A broken file is rejected with the reason.

<p align="center"><img src="assets/candidate_upload_rejected.png" width="85%" alt="A non-PDF file rejected with a clear reason"></p>

### 6. Your resume history, and deleting your data
Every version stays in your history and can be made current again. "Delete my account" removes your
login, profile, resumes and matches.

<p align="center"><img src="assets/candidate_history.png" width="85%" alt="Resume history and delete my data"></p>

### Behind the scenes
Recruiters and admins also crawl job sites, upload resumes in bulk, see each job's best-fit candidates
and export CSV/JSON (see [Getting Started](#getting-started)). Every feature is a documented REST
endpoint:

<p align="center"><img src="assets/swagger.png" width="85%" alt="Swagger API docs"></p>

### DevBoard: the JavaScript job site we crawl

<p align="center"><img src="assets/devboard.png" width="85%" alt="DevBoard demo job board"></p>

All people and companies in these screenshots are fake (generated with Faker and our own templates).

---

## Table of Contents

- [Demo Video](#demo-video)
- [Overview](#overview)
- [Core Capabilities](#core-capabilities)
- [System Architecture](#system-architecture)
- [Processing Pipeline](#processing-pipeline)
- [Getting Started](#getting-started)
- [What's Done and What's Not](#whats-done-and-whats-not)
- [How Matching Works](#how-matching-works)
- [Hand Check: 5 Candidates' Top 3 Jobs](#hand-check-5-candidates-top-3-jobs)
- [Evaluation](#evaluation)
- [Design Decisions](#design-decisions)
- [Privacy and Security](#privacy-and-security)
- [Known Limitations](#known-limitations)
- [Technology Stack](#technology-stack)
- [Running Tests and Tools](#running-tests-and-tools)
- [Repository Structure](#repository-structure)
- [Possible Next Steps](#possible-next-steps)
- [Documentation](#documentation)
- [Time Spent](#time-spent)
- [Author](#author)

---

# Overview

**The problem.** A recruiter has job postings spread across websites and a pile of resumes, some of
them scanned. Matching them by hand is slow, and keyword-search tools give a number without saying why.

**What this does.**
1. **Collects jobs:** a polite crawler (robots.txt, rate limits, domain allow-list) reads a static job site and a JavaScript-rendered one.
2. **Reads resumes:** PDFs are validated and parsed into name, contact, title, skills, years, education and summary. Two-column layouts and tables are handled, and scanned PDFs go through OCR.
3. **Normalises skills:** "JS", "ReactJS", "k8s" and "Postgres" become JavaScript, React, Kubernetes and PostgreSQL, through our own ~200-skill taxonomy.
4. **Scores every candidate against every job** from 0 to 100, and explains each score skill by skill.
5. **Shows and exports the results:** a web UI, a REST API with OpenAPI docs, and CSV/JSON exports.

Crawling, parsing and matching all run as **background tasks** with live progress and logs, so nothing blocks.

**No AI model makes the decisions.** Matching is a transparent formula over normalised skills, so every
point of every score can be traced back to a rule. How AI tools were used to *build* the project is in
[`AI_USAGE.md`](AI_USAGE.md).

---

# Core Capabilities

<table>
<tr>
<td width="50%">

### Polite crawler, static and dynamic
Breadth-first with depth and page limits, URL normalisation, robots.txt (RFC 9309), per-domain rate
limit, retries with backoff and `Retry-After`. Plain HTTP by default; headless Chromium only when a page
needs JavaScript, detected automatically.

</td>
<td width="50%">

### Resume parsing with OCR
Upload one or many PDFs (≤ 20 MB). Real-PDF check, clear errors for encrypted or damaged files,
reading order for two-column layouts, table rows, and Tesseract OCR for scanned resumes.

</td>
</tr>
<tr>
<td>

### Skill normalisation
Synonyms, spellings and typos map to one skill. Ambiguous words (Go, R, Excel, Spring) only count in
the right context. Implications such as Django → Python give partial credit.

</td>
<td>

### Explainable scoring
`70 required + 15 nice-to-have + 10 experience + 5 location`. Every match shows matched and missing
skills and a sentence built from the same numbers, so the explanation can never disagree with the score.

</td>
</tr>
<tr>
<td>

### Background tasks
A database-backed queue with an atomic claim. Queued → running → completed / failed / cancelled, with
progress, timestamped logs, cancel, and recovery of crashed tasks.

</td>
<td>

### Privacy by default
Encrypted email and phone, masked logs and exports, three roles, an audit log, a right-to-be-forgotten
delete, and a retention purge for raw PDFs.

</td>
</tr>
</table>

---

# System Architecture

`docker compose up` starts five containers:

```mermaid
graph LR
    U["Browser"] -->|":3000"| UI["ui<br/>nginx: HTML/JS + /api proxy"]
    UI -->|"/api/*"| API["api<br/>FastAPI"]
    U -.->|":8000/docs"| API
    API --> DB[("db<br/>PostgreSQL 16")]
    W["worker<br/>crawl · parse · OCR · match"] --> DB
    W -->|"HTTP / headless Chromium"| MS["mock-site<br/>DevBoard (nginx :8080)"]
    W -->|"HTTP"| EXT["realpython.github.io<br/>Fake Python Jobs"]
```

- **`api` and `worker` share one image** and talk only through the database: the API writes a task row, and the worker claims it with `UPDATE ... WHERE status='queued'`.
- **The UI and the API share one origin:** nginx serves the UI and forwards `/api/` to the API, so there's no CORS setup and the login token never goes to another host.

---

# Processing Pipeline

```mermaid
flowchart TD
    A["Crawl task<br/>(static or JavaScript site)"] --> B["Site extractor<br/>title, company, location, salary, dates, description"]
    B --> C["Validate + normalise<br/>(Pydantic, de-duplicate by fingerprint)"]
    C --> D["Skills from the ad<br/>required / nice-to-have / min. years"]
    R["Resume upload"] --> S["Validate PDF<br/>(size, magic bytes, encrypted, damaged)"]
    S --> T["Text with layout<br/>or OCR if scanned"]
    T --> V["Parse fields + skills"]
    D --> M["Match task<br/>score every changed pair"]
    V --> M
    M --> O["Top 10 per candidate / per job<br/>UI · REST API · CSV/JSON export"]
```

Matching runs automatically after every crawl and upload, and only re-scores what changed.

---

# Getting Started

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

## Try it (the demo path)
1. **Tasks → Start a crawl:**
   - Static site: seed `https://realpython.github.io/fake-jobs/` (needs internet), max depth 1, **max pages 120** (the form's default of 30 stops before all 100 jobs).
   - Dynamic site: seed `http://mock-site/` with **max depth 6** and **max pages 120**. Its job list is paginated, and each "next page" is one level deeper.

   Watch the progress bar and the live log.
2. **Upload:** drop the PDFs from `samples/resumes/`. The two `*_scanned.pdf` files go through OCR, and the three `bad_*.pdf` files are rejected with a reason.
3. **Candidates → a name:** their best-fit jobs, with matched and missing skills. Then open a job: its best-fit candidates.
4. **Export:** CSV/JSON buttons on the *Jobs* and *Candidates* pages. *Candidates* also has a "Match table (top 10 per candidate)" button.

Matching runs automatically after every crawl and upload: you never start it by hand.

## Useful Docker commands

| Command | What it does |
|---|---|
| `docker compose up -d --build` | Build if needed and start everything in the background |
| `docker compose ps` | Show the 5 services and their state |
| `docker compose logs -f api worker` | Follow the API and worker logs |
| `docker compose down` | Stop everything, keep the data |
| `docker compose down -v` | Stop everything and **delete** the data (database + uploads) |

---

# What's Done and What's Not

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
- a CI pipeline (GitHub Actions: tests, the evaluation gate and a Docker build on every push)

**Our own extras:**
- login with admin / recruiter / candidate roles
- encrypted email and phone, masked logs, an audit log, a right-to-be-forgotten delete, and a retention purge
- resume versions with rollback
- candidate self-service (`/me`)
- an offline evaluation (`make eval`)

### Not done
- **Semantic matching with embeddings** ("Could"). Left out on purpose: scores must stay explainable skill by skill, and it would need a model download. See [design decisions](#design-decisions).
- **Database migrations:** tables are created with `create_all`. Fine for a new schema; a real deployment would use Alembic.
- **Skill levels:** "5 years of Python" and "used Python once" count the same.
- **Hosting online:** it runs locally with Docker Compose, as the brief asks. It isn't deployed to a public server.

---

# How Matching Works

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

# Hand Check: 5 Candidates' Top 3 Jobs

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
stronger penalty when years are far below the minimum. The [evaluation](#evaluation) found the same thing.

---

# Evaluation

`python scripts/eval.py` (or `make eval`) runs offline in ~3 seconds, using the same functions as the
app. It also runs in CI and fails the build if a metric drops below its minimum. Full report:
[`eval/REPORT.md`](eval/REPORT.md). What each number means: [`eval/README.md`](eval/README.md).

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

# Design Decisions

Every decision, with the alternatives and trade-offs, is in [`docs/DECISIONS.md`](docs/DECISIONS.md).
The main ones:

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

# Privacy and Security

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

# Known Limitations

- **The data is mostly generated.** Our resumes are machine-made, a best case for a rule-based parser; real resumes with unusual layouts will parse worse. Fake Python Jobs descriptions are filler text, so most of those jobs have no skills, and they correctly score low.
- **Experience is a weak signal.** It's only 10 points, and juniors get 0 for any job with a minimum (see the hand check).
- **Skills are present or absent.** There's no skill level, and free-text phrasing like "I write Go every day" or "run load tests" can be missed. Tools missing from the taxonomy (e.g. ArgoCD, Entity Framework) aren't recognised.
- **Location compares city names, not distance.** Noida and Delhi don't match.
- **Crawl depth counts pagination too.** A paginated site needs `max_depth` of at least its number of list pages.
- **Scale.** The database-polling queue suits a few workers, not hundreds. Scoring every pair in Python is fine for thousands of pairs, but millions would need pre-filtering. Search uses `LIKE`, with no full-text index.
- **No migrations.** Tables are created with `create_all`.
- **No email verification at sign-up.** A candidate account is linked to an uploaded resume by matching the email, but the app doesn't check that the person owns that email. Someone who knows a candidate's email could sign up first and see that profile. A real deployment needs a verification link or an invite from the recruiter.
- **The login-lockout counter is in memory, per process.** It resets on restart.
- **The login token is kept in `sessionStorage`.** Page scripts could read it; the CSP and the no-`innerHTML` rule are what protect it.
- **Task history keeps upload file names.** After a candidate is deleted, old resume-task logs can still show the original file name, which often contains the person's name.
- **The Docker image is ~3.9 GB** (Chromium + Tesseract).
- **PyMuPDF is AGPL-licensed.**

---

# Technology Stack

| Layer | Technologies |
|---|---|
| Backend API | Python 3.12, FastAPI, Pydantic, SQLAlchemy |
| Database | PostgreSQL 16 (Docker), SQLite (local without Docker) |
| Background work | Database-backed task queue + worker process |
| Crawling | httpx, BeautifulSoup, Playwright (headless Chromium) |
| Resumes | PyMuPDF, Tesseract OCR |
| Security | Fernet encryption, HMAC, JWT, scrypt |
| Frontend | Plain HTML + ES modules, served by nginx |
| Infrastructure | Docker Compose (5 services), GitHub Actions CI |
| Docs | OpenAPI / Swagger |

---

# Running Tests and Tools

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

---

# Repository Structure

```text
job-matcher/
├── backend/
│   ├── app/
│   │   ├── routers/          REST endpoints (auth, tasks, resumes, jobs, candidates, me, export, admin)
│   │   ├── tasks/            database task queue, task context (progress, logs)
│   │   ├── crawler/          breadth-first crawler, robots.txt, rate limits, headless browser
│   │   ├── extractors/sites/ one file per job site
│   │   ├── resumes/          upload validation, PDF text + OCR, field parser
│   │   ├── skills/           taxonomy.toml + normaliser + job-ad skill extraction
│   │   ├── matching/         score_match() and the match task
│   │   ├── crypto.py         encryption, lookup hash, masking
│   │   └── worker.py         the background worker
│   ├── tests/                176 offline tests with saved HTML and PDF fixtures
│   └── Dockerfile
├── ui/public/                plain HTML/JS UI (nginx on :3000)
├── mock_site/public/         DevBoard, the JavaScript job board (nginx on :8080)
├── scripts/                  eval.py, export_samples.py, data generators, dev UI server
├── eval/                     labelled data and the evaluation report
├── samples/                  sample resumes and exported outputs
├── docs/DECISIONS.md         every decision: what, why, alternatives, what was verified
├── assets/                   README screenshots
├── .github/workflows/ci.yml  tests + evaluation + Docker build on every push
├── docker-compose.yml
└── .env.example
```

---

# Possible Next Steps

Not done; listed because the evaluation and the hand check point to them:
- A stronger experience penalty when a candidate is far below a job's minimum years.
- Skill levels (years per skill) instead of present / absent.
- Database migrations with Alembic.
- Full-text search indexes for large job tables.
- Optional embeddings as a *second opinion* next to the explainable score, for paraphrases the taxonomy misses.

---

# Documentation

| Document | What's in it |
|---|---|
| [`docs/DECISIONS.md`](docs/DECISIONS.md) | Every engineering decision, step by step: what, why, alternatives, trade-offs, what was verified |
| [`DATA_SOURCES.md`](DATA_SOURCES.md) | The job sites, the robots.txt check, and how the sample data was generated |
| [`AI_USAGE.md`](AI_USAGE.md) | Which AI tools were used to build this, and for what |
| [`eval/README.md`](eval/README.md) · [`eval/REPORT.md`](eval/REPORT.md) | What each metric means, and the latest results |
| [`samples/README.md`](samples/README.md) | What each sample output file is |
| http://localhost:8000/docs | The live API reference (when the stack is running) |

---

# Time Spent

**About 20–30 hours** (my own estimate), spread over 15 build steps (the design decisions
of each are in [`docs/DECISIONS.md`](docs/DECISIONS.md)). That covers planning, building with an AI assistant (see
[`AI_USAGE.md`](AI_USAGE.md)), reading and testing every change, Docker setup, the evaluation, and
the documentation. The demo video is not included.

---

# Author

**Sidhant Kumar**, Computer Science Engineering student

- GitHub: https://github.com/sidhantmkumar
- LinkedIn: https://www.linkedin.com/in/sidhant-k-1315ba289/
