# Engineering decisions

One entry per decision: **what we chose**, **why**, and **what else we could have chosen**.
Updated after every build step; the README's "Design decisions" section summarises this file.

---

## Step 1 — Project foundation

### 1.1 Language & web framework: Python + FastAPI
- **Chose:** Python 3.12 with FastAPI.
- **Why:** The hardest parts of this project (PDF parsing, OCR, scraping, text matching) have the best libraries in Python, so one language covers API, worker and parsing. FastAPI generates the **OpenAPI docs the brief requires** automatically (`/docs`), and uses Pydantic, which the brief suggests for validation.
- **Alternatives:** *Django + DRF* — batteries included (admin, auth, migrations) but heavier, and OpenAPI needs an add-on. *Flask* — minimal, but validation and docs must be bolted on. *Node/Express or Go* — fine for APIs, but weaker PDF/OCR/NLP ecosystems would mean calling Python anyway.

### 1.2 Database: PostgreSQL in Docker, SQLite fallback for local dev
- **Chose:** PostgreSQL 16 in docker compose; if `DATABASE_URL` is empty, the app uses a local SQLite file.
- **Why:** Postgres is a real multi-user database: the API and the worker write at the same time safely, and it supports row locking we'll use to hand tasks to the worker. SQLite fallback lets us develop and run tests on this machine without Docker, and keeps tests offline and fast.
- **Alternatives:** *Only SQLite* — simplest, but weak with concurrent writers (API + worker). *MongoDB* — flexible documents, but our data is relational (candidates ↔ matches ↔ jobs) and we need joins and unique constraints. *MySQL* — would work equally; Postgres has better JSON support.

### 1.3 ORM: SQLAlchemy 2.0, tables created with `create_all` (no migrations yet)
- **Chose:** SQLAlchemy 2.0 typed models; `Base.metadata.create_all()` at startup.
- **Why:** Same code works on Postgres and SQLite. For a brand-new project with no production data, migrations add ceremony without benefit.
- **Alternatives:** *Alembic migrations* — the right choice once real data exists; noted as a known limitation. *SQLModel* — merges Pydantic + SQLAlchemy into one class, less code, but mixes "what's stored" with "what the API returns", which we deliberately keep separate (see 1.6). *Raw SQL* — full control, much more code.

### 1.4 Naming: "Job" = job posting, "Task" = background work
- **Chose:** Background crawls/parsing/re-matching are **tasks** (`/tasks`); postings are **jobs** (`/jobs`).
- **Why:** The brief uses "job" for both, and also requires `GET /jobs/{id}/matches` for postings. Two meanings on one URL prefix would confuse users and code.
- **Alternatives:** `/crawl-jobs` + `/jobs`, or `/runs`. "Task" is the common industry term (Celery, Airflow), so it is the clearest.

### 1.5 IDs: random UUID hex strings
- **Chose:** 32-character random IDs for jobs, candidates and tasks.
- **Why:** Not guessable (a user can't walk `/candidates/1`, `/candidates/2`… — matters because candidates hold PII), and both the API and worker can create IDs without asking the database.
- **Alternatives:** *Auto-increment integers* — shorter and readable, but guessable and leak counts. *ULIDs* — sortable by time; nice, but one more dependency for little gain here.

### 1.6 Two layers of models: SQLAlchemy (storage) vs Pydantic (validation/API)
- **Chose:** `models.py` = how data is stored; `schemas.py` = how data is validated coming in and shaped going out.
- **Why:** Lets the API return a *masked* email while the database holds the encrypted real one; lets scrapers produce messy input (`"3 days ago"`, `"$80k"`) that Pydantic cleans before storage. The brief requires every record to be validated.
- **Alternatives:** One combined class (SQLModel) — less code, but masking and input-cleaning get awkward.

### 1.7 Normalisation rules (brief: ISO dates, numbers as numbers, absolute URLs, no duplicates)
- **Dates:** parsed with `python-dateutil`, plus our own handling of "3 days ago", "today", "yesterday" → stored as real dates (ISO in JSON).
- **Salary:** split into `salary_min`, `salary_max` (numbers), `currency`, `period`. Handles `$80k`, ranges, `12-18 LPA` (₹ lakhs). *Alternative:* keep the raw string — but then you can't filter or sort by salary.
- **URLs:** made absolute, lower-case host, fragment and tracking parameters (`utm_*`, `gclid`) removed, query sorted — so the same page is recognised as the same URL. The crawler will reuse this for "fetch each URL once".
- **Duplicates:** each job gets a **fingerprint** = hash of (source + normalised apply URL), or (source + title + company + location) when there's no URL, with a unique constraint. *Alternative:* fuzzy duplicate detection (similar titles) — catches more, but risks merging genuinely different postings.
- **Skills:** de-duplicated case-insensitively; a skill can't be both required and nice-to-have (required wins). Synonym normalisation ("JS" → "JavaScript") comes in the skills step.
- **Remote:** location text like "Remote"/"Anywhere"/"WFH" sets `is_remote=True`, used by the location part of the score.

### 1.8 PII: encrypt email & phone at rest, keep name/city in clear
- **Chose:** Email and phone stored encrypted with **Fernet** (AES-128 + HMAC, from the `cryptography` library) via a custom column type, so code reads/writes plain values and the database only ever sees ciphertext.
- **Why:** Contact details are the most sensitive and least needed fields — matching never uses them. Name and city stay plain because search and location matching need them.
- **Alternatives:** *Database-level encryption (Postgres pgcrypto / disk encryption)* — protects the disk, but anyone with DB access still reads plain text. *Encrypt everything* — breaks search. *No encryption* — simplest, but weak for a resume system.
- **Trade-off:** You can't search by email in SQL, which leads to 1.9.

### 1.9 Finding a candidate by email without storing it: keyed hash (HMAC)
- **Chose:** Store `email_hash = HMAC-SHA256(secret, lowercase email)` with a unique index.
- **Why:** When the same person uploads a new resume, we look up the hash to attach it as a **new version** instead of creating a duplicate candidate. HMAC (with a secret) instead of plain SHA-256 because plain hashes of emails can be reversed by guessing common emails.
- **Alternatives:** *Deterministic encryption* — also searchable, but more complex. *Plain email column* — defeats 1.8.

### 1.10 PII masking in logs
- **Chose:** `redact_pii()` masks emails (`j***@gmail.com`) and phone numbers (`***10`) in any text before it is written to task logs.
- **Why:** Logs are shown in the UI to recruiters and are copied around when debugging; they are a classic leak path.
- **Alternatives:** Never log anything from resumes — safer but makes debugging parsing failures very hard. A logging filter on Python's `logging` — we'll also apply this.

### 1.11 Resume versions as a separate table
- **Chose:** `Candidate` (stable identity + current profile) and `ResumeVersion` (each upload with its parsed snapshot). `Match.previous_score` keeps the old score.
- **Why:** Supports the "update my resume" feature: history, rollback, and "Backend Dev: 62 → 81" score changes.
- **Alternatives:** *Overwrite the candidate on re-upload* — simplest, loses history. *Full event sourcing* — complete audit trail, far too heavy for this.

### 1.12 Configuration: environment variables via `pydantic-settings`
- **Chose:** All settings in `config.py`, read from env / `.env`, with `.env.example` committed (brief requires it).
- **Why:** Standard "12-factor" practice: same image, different settings per environment; secrets never committed.
- **Alternatives:** YAML/TOML config files — fine, but env vars are what Docker expects.

### 1.13 One Docker image for API and worker
- **Chose:** One `backend` image; compose starts it twice with different commands.
- **Why:** API and worker share models and code; one build, no version drift.
- **Alternatives:** Separate images — smaller each, but duplicate dependencies and risk of mismatched code.

### 1.14 UI without a build step (because Node is not installed)
- **Chose (for later):** Plain HTML + JavaScript served by nginx.
- **Why:** No Node/npm needed on this machine; brief says "simple is fine"; fewer moving parts to explain.
- **Alternatives:** *React + Vite* — nicer component model, needs Node to build. *Server-rendered Jinja templates in FastAPI* — also no build, but mixes UI into the API.

### Verified (step 1)
Smoke test (local SQLite): health endpoint OK; email stored as ciphertext and decrypts correctly; log masking works; job validation cleans HTML, detects remote, converts "3 days ago" to a date, strips tracking params, de-dupes skills; relative seed URL rejected. Found & fixed: `"12-18 LPA"` parsed as 12 → 1,800,000 (unit applied to only one number).

---

## Step 2 — Login, roles and the background task system

### 2.1 Login tokens: JWT (stateless bearer tokens)
- **Chose:** On login the API returns a signed JWT (HS256, 8-hour expiry) holding the user id and role. Every request sends it as `Authorization: Bearer ...`.
- **Why:** The API and the UI are separate services; a bearer token works for both the UI and API clients like Swagger or curl. No server-side session store needed.
- **But we still load the user from the DB on every request** (`deps.get_current_user`), so a deleted user or a changed role takes effect immediately instead of when the token expires. This removes JWT's usual weakness (can't revoke) at the cost of one tiny query.
- **Alternatives:** *Server-side sessions with cookies* - easy revocation, but needs CSRF protection and a session store. *OAuth with Google/GitHub* - no passwords to store, but needs internet and app registration, which breaks the "runs fully local with docker compose" requirement.

### 2.2 Password hashing: scrypt from Python's standard library
- **Chose:** `hashlib.scrypt` (N=2^14, r=8, p=1, random 16-byte salt), stored as `scrypt$N$r$p$salt$hash`. Compared with `hmac.compare_digest` (constant time, so response timing doesn't leak how many bytes matched).
- **Why:** Password hashes must be slow and memory-hungry so stolen hashes can't be brute-forced on GPUs. scrypt is memory-hard and on OWASP's recommended list.
- **What happened:** We first chose **Argon2id** (`argon2-cffi`, OWASP's first choice), but Windows Application Control on the development machine blocked its native DLL. Rather than weaken a security control, we switched to scrypt, which is built into Python and needs no native add-on. Parameters are stored inside each hash, so they can be raised later without breaking existing passwords.
- **Alternatives:** *Argon2id* - slightly stronger; easy to switch back in Docker. *bcrypt* - classic and fine, but it's also a native package and truncates passwords at 72 bytes. *SHA-256 + salt* - **wrong**: far too fast to resist brute force.

### 2.3 Three roles, checked by a reusable dependency
- **Chose:** `admin` (manages users, sees everything), `recruiter` (crawls, uploads, views matches), `candidate` (only their own data). Endpoints declare `Depends(staff_only)` / `Depends(admin_only)`.
- **Why:** The role check sits next to each endpoint, so it's easy to read and test.
- **Self-registration always creates a candidate.** Staff accounts can only be created by an admin, so nobody can sign up as a recruiter and read every resume.
- **Candidates get 404 (not 403) for other people's tasks**, so they can't discover which ids exist.
- **Alternatives:** *Permission lists per user (RBAC tables)* - more flexible, overkill for three fixed roles. *Row-level security in Postgres* - very strong, but doesn't work on SQLite and is harder to explain.

### 2.4 Login brute-force protection
- **Chose:** After 5 failed logins for an email within 15 minutes, that email is blocked (HTTP 429). Unknown email and wrong password return the **same** message.
- **Why:** Stops password guessing, and stops attackers learning which emails have accounts.
- **Trade-off:** The counter is in memory, so it resets on restart and doesn't share across several API containers. With more than one API replica it would move to Redis or the database. This is listed as a known limitation.
- **Alternatives:** CAPTCHA (bad for API clients), a per-IP limit (easy to bypass by changing IP, and blocks offices that share one IP).

### 2.5 Demo users seeded from `.env`
- **Chose:** On startup, create the admin and recruiter from `SEED_*` variables if they don't exist.
- **Why:** `docker compose up` must give a working, log-in-able system with no manual steps (brief: setup in 3 commands or fewer).
- **Alternatives:** A `create-admin` command (one more setup step), or hard-coded users (credentials in code).

### 2.6 Task queue: the database itself (no Redis or Celery)
- **Chose:** Tasks are rows in the `tasks` table. The worker claims one with an atomic `UPDATE ... SET status='running' WHERE id=? AND status='queued'`. If two workers race, only one UPDATE changes a row, and the other sees `rowcount = 0` and moves on.
- **Why:**
  1. One less service to run and explain.
  2. Status, progress, logs and cancel flags have to live in the database anyway so the UI can show them. A separate queue would mean keeping two systems in sync.
  3. Works on both Postgres and SQLite.
  4. Tasks survive restarts, because they're just rows.
- **Alternatives:** *Celery + Redis* - the industry standard, with retries, scheduling and many workers, but two more containers and its own state that must be mirrored into the DB for the UI. *RQ (Redis Queue)* - simpler than Celery, still needs Redis. *Postgres `SELECT ... FOR UPDATE SKIP LOCKED`* - the best pattern on Postgres, but doesn't exist in SQLite; our UPDATE-with-condition gives the same safety on both.
- **Scale limit:** Polling once a second is fine for a few workers. With hundreds of workers or thousands of tasks a minute, a real broker wins.

### 2.7 Handler registry ("plug-in" task types)
- **Chose:** Each kind of work is one function, registered with `@task_handler(TaskType.crawl)`. The worker loop never changes when a new type is added.
- **Why:** Same idea the brief asks for with extractors ("adding a new site = one new file"), applied to tasks.
- **Alternatives:** A big `if type == ...` in the worker - simpler at first, grows into a mess.

### 2.8 TaskContext: how a handler reports progress
- **Chose:** Handlers get a `ctx` object with `log()`, `set_progress()`, `check_cancelled()` and `save_checkpoint()`. Each call uses its own short DB session and commits immediately.
- **Why:** Progress and logs show up in the UI **while** the task runs, not only at the end. Handlers don't need to know about the database, which makes them easy to test.
- **Alternatives:** Handlers write to the DB directly - more coupling. Keep logs in memory and save at the end - no live progress, and logs are lost if the task crashes.

### 2.9 Cancellation is cooperative
- **Chose:** Cancelling a **queued** task marks it cancelled immediately (atomically, so it can't race the worker). Cancelling a **running** task sets `cancel_requested`, and the handler stops at its next `check_cancelled()`, which comes between pages or files.
- **Why:** Killing a thread or process mid-write can leave half-saved data. Stopping between units of work is always clean.
- **Trade-off:** A cancel takes effect after the current page or file finishes (a few seconds), not instantly.
- **Alternatives:** Kill the worker process - instant, but unsafe and it kills other work too.

### 2.10 One failure never crashes the worker
- **Chose:** `run_task` catches every exception, turns it into status `failed` with a readable error (PII-masked), and writes a short traceback to the task's logs at DEBUG level. The worker loop also survives database hiccups.
- **Why:** The brief says one bad page never crashes a job; the same principle applies one level up: one bad task never stops the worker.

### 2.11 Crash recovery and resume: heartbeat + checkpoint
- **Chose:** While a task runs, every log or progress update refreshes `heartbeat_at`. Every 60 seconds the worker looks for `running` tasks with no heartbeat for 5 minutes (their worker died), and puts them back in the queue. A handler can save a `checkpoint` (e.g. the crawl's remaining URLs) and continues from it on the next attempt. After 3 attempts the task is marked failed so it can't loop forever.
- **Why:** Containers restart. Without this, a task would show "running" forever. It also gives us the brief's "resume a stopped crawl" extra almost for free.
- **Alternatives:** Mark crashed tasks failed and let the user re-run them - simpler, but loses all progress.

### 2.12 Live progress: polling with `after_id`
- **Chose:** The UI polls `GET /tasks/{id}` and `GET /tasks/{id}/logs?after_id=<last seen>`, which returns only new lines.
- **Why:** Simple, works through any proxy, each poll is tiny, and it's easy to debug with curl.
- **Alternatives:** *Server-Sent Events (SSE)* - true push, slightly more complex, and proxies can buffer it. *WebSockets* - two-way, more than we need for one-way log streaming. Both could be added later on top of the same `after_id` query.

### 2.13 PII guardrails added in this step
- A logging filter masks emails and phone numbers in **every** log line of the API and worker processes (`logging_setup.py`), not just task logs.
- Error messages stored on failed tasks are masked too (tested: an email inside an exception doesn't reach the DB).
- An audit log entry is written when an admin creates a user. Candidate view, export and delete entries come with those endpoints.

### Verified (step 2)
20 automated tests pass, offline, each on a fresh temporary SQLite database:
- login, the same error for wrong password and unknown email, lockout after 5 failures, bad or missing tokens
- self-registration creates only candidates and links to an existing profile by email hash
- role checks for admin, recruiter and candidate
- crawl task creation and validation, candidates can't see staff tasks
- cancel while queued and while running, filtered task list, incremental logs
- successful run with progress and result, failure with the PII masked, unknown task type
- a task can't be claimed twice, a stale task is re-queued and later given up, a checkpoint is resumed

The real `python -m app.worker` process was also run against a local database: it claimed a queued task and recorded a clean failure, as expected, because the crawler isn't built yet.

---

## Step 3 — Skills taxonomy and normaliser

### 3.1 Our own curated skills list (not ESCO)
- **Chose:** A hand-curated `taxonomy.toml` with about 200 tech skills in 11 categories. Each skill has one canonical name plus the other ways people write it ("JS", "ecmascript" → JavaScript).
- **Why:** The brief allows "your own skills list or a taxonomy such as ESCO". Our jobs and resumes are software roles, and a focused list gives precise matches you can read and explain line by line. Adding a skill is one line.
- **Alternatives:**
  - *ESCO* - about 13,000 skills, multilingual, official EU taxonomy. But its labels are long phrases ("use JavaScript", "manage software development projects"), it's weak on modern tool names (k8s, Next.js), and it needs a download plus heavy mapping. It would be the right choice for a non-tech or multi-industry platform.
  - *Lightcast / LinkedIn skills* - commercial or API-gated.
  - *Learn skills with an NLP model (spaCy NER / an LLM)* - finds skills we never listed, but is less predictable, harder to explain, and needs a model download.

### 3.2 File format: TOML, read with Python's built-in `tomllib`
- **Chose:** TOML, grouped by category: `"React" = ["reactjs", "react.js"]`.
- **Why:** Easy for a human to read and edit, allows comments, and Python 3.11+ reads it with no extra package (which also avoids another native-DLL problem on this machine).
- **Alternatives:** *YAML* - similar readability but needs PyYAML. *JSON* - no comments, noisy quotes. *A database table* - editable at runtime, but then the list isn't in git and isn't reviewable in a PR.

### 3.3 Matching key: ignore case and separators, keep `++` and `#`
- **Chose:** `skill_key()` lowercases and removes spaces, dots, dashes and underscores, so "Node.js" = "nodejs" = "node js". But `++` becomes `pp` and `#` becomes `sharp`, so C, C++ and C# stay three different skills.
- **Why:** Most spelling variation is punctuation. Handling it with one rule means the taxonomy only lists *real* aliases, not every punctuation variant.
- **Safety check:** When the taxonomy loads, it fails loudly if two skills claim the same alias, or if an implication names a skill that doesn't exist. Typos in the list are caught by tests, not in production.

### 3.4 Two different jobs: "normalise a skill" vs "find skills in text"
- **Chose:** `normalize()` is for values that are *already* skills (a resume's Skills section, a job's tag list), where "go" clearly means Go. `extract()` is for free text (descriptions, summaries), where "go" is usually the verb.
- **Why:** The same word needs different treatment depending on where it appears. Treating everything as free text would miss skills in lists. Treating everything as a list would find "Go" in "go far".

### 3.5 Free-text extraction: one big regex, longest alias first
- **Chose:** All aliases compiled into one case-insensitive regex, ordered longest first, with custom boundaries:
  - "Spring Boot" wins over "Spring" and "React Native" over "React".
  - "Java" can't match inside "JavaScript", and "C" can't match inside "C++".
  - ".NET" needs its dot, so "net income" doesn't count.
- **Why:** Fast (one pass over the text), predictable, and every match can be traced to an alias in the file.
- **Alternatives:** *Split into words and look up 1–4-word groups* - same idea, more code, and struggles with "C++" or "CI/CD". *spaCy PhraseMatcher* - nice, but a big dependency for what a regex does. *Embeddings or an LLM* - catches paraphrases ("built web UIs" → frontend) but isn't explainable or deterministic.

### 3.6 Ambiguous words need extra evidence
- **Chose:** Two rule lists in the taxonomy:
  - `case_sensitive`: count only when written exactly ("Rust" yes, "rust" no; "REST" yes, "the rest" no).
  - `needs_context`: very short or common words (Go, R, C, "containers", "leadership"…) count only in a list-like spot: between commas, slashes, bullets or brackets, or after with / in / using / and.
- I also **removed aliases that are too risky** in resumes and ads: "cv" (means résumé), "next" and "nest" (ordinary words), "py", "ts", "sh", "dl".
- **Why:** Precision matters more than recall here. A false skill inflates someone's match score, and the brief requires matched skills to be shown, so a wrong one would be visible.
- **Trade-off:** "I write Go every day" is missed in free text, though it's still caught if "Go" appears in the Skills list. Accepted.

### 3.7 Typos: fuzzy matching only for explicit skill lists
- **Chose:** If an explicit skill isn't found, Python's built-in `difflib` looks for a very close match (90% similar, at least 5 characters). It's never used on free text. A known skill with extra letters on the end is rejected ("Scalar" is not "Scala"; the test caught this).
- **Why:** Resumes contain typos ("Javascirpt", "Kubernets"). Short words and free text would give too many false matches.
- **Alternatives:** *rapidfuzz* - faster and better scoring, but a native package (the same DLL-blocking risk), and our list is small enough that difflib is instant.

### 3.8 Unknown skills are kept, not thrown away
- **Chose:** `normalize_list` keeps items it doesn't recognise (tidied up) by default.
- **Why:** Silently dropping "Basket Weaving" or a niche tool would lose what the person wrote. Unknown skills still match a job that uses exactly the same term.
- **Alternatives:** Drop unknowns - cleaner data, but loses information; available with `keep_unknown=False`.

### 3.9 Skill implications ("Django → Python")
- **Chose:** An `[implies]` table, followed in chains (Next.js → React → JavaScript). Stored now, used by matching in a later step, and always shown in the explanation as "Python (implied by Django)".
- **Why:** A candidate who lists Django obviously knows Python. Without this they'd show Python as "missing", which looks wrong in the hand check.
- **Alternatives:** Ignore it (simpler, but unfair misses). A full skill graph like ESCO's relations - richer, heavier.
- **Planned in matching:** an implied skill may count for slightly less than a listed one; that's decided in the matching step.

### 3.10 Required vs nice-to-have: read the ad line by line
- **Chose:** `split_job_skills()` walks the description line by line:
  - Section headers set the mode: "Requirements:" / "Must have" → required; "Nice to have" / "Bonus" / "Preferred" → nice; "Benefits" / "About us" / "What we offer" → ignored.
  - Inline phrases like "is a plus" or "(preferred)" make **only that line** nice-to-have.
  - "Nice to have: Docker" on one line affects only that line.
  - Text before any header counts as required.
  - If a skill appears in both lists, required wins.
- **Why:** Job ads have no fixed format, but they follow these conventions closely. Ignoring Benefits stops "free Excel training" from becoming a requirement.
- **Alternatives:** *Everything is required* - simplest, but candidates get penalised for missing bonus skills. *An ML classifier* - needs labelled training data we don't have. If a site's HTML clearly separates the sections, its extractor can pass them directly and skip this.

### 3.11 Minimum years of experience
- **Chose:** A regex catches "3+ years", "3-5 yrs", "at least two years" and "minimum of 4 years". A range takes its lower number. With several mentions, we take the **largest** minimum ("2 years of Docker, 5+ years backend" → 5), because the overall bar is the strictest one. "Years old" and "years ago" are ignored, as are values above 30.
- **Why:** Feeds the 10-point experience part of the score.
- **Bug found and fixed:** "20 years old" was read as 20 years, because the regex backtracked from "years" to "year" and slipped past the "old" check.
- **Alternative:** Take the smallest number - kinder to candidates, but understates real requirements.

### 3.12 Normalisation happens at the validation layer
- **Chose:** The Pydantic schemas (`JobIn`, `CandidateParsed`) run every skill list through the taxonomy.
- **Why:** No code path can store "ReactJS" and "React" as two different skills. Every extractor and parser gets normalisation for free.

### Verified (step 3)
59 tests pass (39 new), all offline. They cover:
- synonyms from the brief ("JS" → JavaScript, "ReactJS" → React) plus golang, k8s, Postgres, sklearn and .NET
- C, C++ and C# kept distinct
- typo correction, and the "Scalar" false positive rejected
- everyday words ignored: "go far", "rest", "CV", "C-level", "Plan C", "net income"
- "Java" not found inside "JavaScript", longest match wins
- ambiguous words accepted in list context
- implication chains
- taxonomy conflict detection
- required vs nice vs benefits split, inline headers
- 7 experience phrases
- synonym normalisation inside the job schema

---

## Step 4 — Crawler core

### 4.1 Breadth-first order with a queue and a "seen" set
- **Chose:** A FIFO queue of `(url, depth)`. A URL is marked *seen* when it is **queued**, not when fetched, so it can never be queued twice. Redirect targets are added to *seen* too.
- **Why:** Breadth-first (the brief's requirement) visits listing pages before going deep, so a small `max_pages` still finds the most jobs. Marking at queue time is what guarantees "fetch each URL once".
- **Alternatives:** *Depth-first* - dives into one branch and can burn the page budget on it. *Priority queue* (e.g. job detail pages first) - smarter, but not what was asked; possible later.

### 4.2 URL normalisation decides "same page"
- **Chose:** Reuse `normalize_url` from step 1: absolute, lower-case host, `#fragment` removed, tracking parameters (`utm_*`) removed, query sorted. Links to PDFs, images, CSS/JS and `mailto:`/`tel:`/`javascript:` are dropped before queuing.
- **Why:** `/jobs/1`, `/jobs/1#apply` and `/jobs/1?utm_source=feed` are the same page; without this they'd be fetched three times (tested).
- **Trade-off:** We keep other query parameters (like `?page=2`), because they often matter. A site that puts session ids in URLs would still create duplicates; its extractor can clean those.

### 4.3 Domain allow-list at two levels (SSRF protection)
- **Chose:**
  1. A **server-wide** list in `.env` (`CRAWLER_ALLOWED_DOMAINS`). A crawl request is rejected (HTTP 422) if its seed or allowed domains are outside it.
  2. A **per-crawl** list (defaults to the seed's domain). Every link and **every redirect hop** is checked against it.
- **Why:** A crawler is a machine that fetches any URL you give it. Without this, a recruiter account could point it at `http://db:5432`, other containers or the cloud metadata address `169.254.169.254` (tested). This is called SSRF (server-side request forgery). Redirects are followed by hand, because an allowed site could otherwise bounce us into the internal network (tested).
- **Matching rule:** `jobs.example.com` matches `example.com`, but `badexample.com` does not (we compare whole labels, not a string suffix).
- **Alternatives:** *Block private IP ranges* - also good, but the mock job site lives at a private Docker address, and DNS can change between the check and the request. An explicit list is simpler to reason about.

### 4.4 robots.txt: Python's built-in parser, RFC 9309 rules for errors
- **Chose:** `urllib.robotparser`, fetched once per host and cached for the whole crawl. What happens depends on how fetching robots.txt went:
  - **2xx:** obey the file.
  - **4xx** (e.g. 404, no file): everything allowed.
  - **5xx, 429 or unreachable** (after retries): treat the whole host as disallowed.
  - A `Crawl-delay` in the file slows us down; it can never make us faster than our own default.
- **Why:** RFC 9309 is the official robots standard, and these are its rules. "Server error → don't crawl" is the cautious reading: if we can't see the owner's rules, we don't assume permission.
- **Gotcha we handled:** Python's parser silently refuses every URL unless it's marked as loaded (`parser.modified()`); missing this makes a crawler that does nothing.
- **Alternatives:** *Protego / reppy* - more exact on wildcard rules, but extra packages (reppy is native). *Ignoring robots* - not acceptable; the brief requires automatic enforcement.

### 4.5 Rate limit per domain
- **Chose:** At most one request per host per `CRAWLER_DEFAULT_DELAY_SECONDS` (1s), or the robots `Crawl-delay` if that's bigger. Different hosts don't wait for each other. The robots.txt request is rate-limited too.
- **Why:** Be a good guest: don't overload small sites, and avoid getting banned.
- **Alternatives:** *A token bucket* - allows short bursts; unnecessary here. *A global limit* - would needlessly slow multi-domain crawls.

### 4.6 Retries: exponential backoff with jitter, honouring Retry-After
- **Chose:** Retry timeouts, network errors, 429 and 500/502/503/504, up to `CRAWLER_MAX_RETRIES` (3) times:
  - The wait doubles each time (about 1s, 2s, 4s), plus up to 50% random extra ("jitter"), so many clients don't retry in lock-step.
  - For 429 and 503 we use the server's `Retry-After` value instead (seconds or a date), capped at 60s.
  - Other 4xx errors (404, 403) are **never** retried, because retrying can't fix them.
- **Why:** These are exactly the failures that are often temporary. Respecting Retry-After is what the server explicitly asked for.
- **Alternatives:** *tenacity* - a good retry library, but our rules fit in about 30 lines that are easy to read and test. *A fixed delay* - hammers struggling servers.

### 4.7 "One bad page never crashes a job"
- **Chose:** Every failure type becomes a log line plus a counter in the result, and the crawl continues:
  - network or HTTP error
  - non-HTML response
  - response too large
  - an exception inside the extractor
  - a job that fails validation
- **Why:** This is a brief requirement. The final task result (e.g. `pages_failed: 2`, `errors: {"HTTP 500": 1}`) shows what went wrong without digging through logs.
- **Safety limit added:** responses over 5 MB are cut off (streamed and counted), so one huge or malicious page can't exhaust memory.

### 4.8 Fetcher abstraction (HTTP now, browser in step 5)
- **Chose:** A fetcher does **one** attempt. Retries, rate limit and robots are layered on top by the crawler, so they apply equally to the headless-browser fetcher we add next.
- **Why:** The politeness rules are written once, not duplicated per fetch method.
- **HTTP client:** `httpx`, synchronous. *Alternatives:* `requests` (no built-in mock transport for offline tests, no HTTP/2), `aiohttp`/async httpx (concurrent fetching). Since politeness limits us to about one request per second per site anyway, async adds complexity for little speed here.

### 4.9 Checkpoint and resume
- **Chose:** Every 5 pages the crawler saves `{queue, seen, stats}` to the task's `checkpoint`. If the worker dies, the task is re-queued (step 2) and the crawler continues from the checkpoint without re-fetching earlier pages (tested).
- **Why:** This is one of the brief's "Could" extras ("resuming a stopped crawl") and also makes crashes cheap.
- **Trade-off:** Up to 4 pages may be fetched again after a crash. That's harmless, because saving jobs is an idempotent upsert (4.11).

### 4.10 Extractor plug-ins discovered automatically
- **Chose:** `Extractor` base class: `name`, `domains`, `needs_browser`, and `extract(page) → jobs + links`. The registry imports every file in `extractors/sites/` and collects the subclasses. The extractor is picked by name, or automatically from the seed URL's domain.
- **Why:** The brief: "adding a new site = one new file". The crawler knows nothing about any specific site.
- **Alternatives:** *Python entry points* - meant for plugins in separate packages, too much ceremony here. *A hand-written dict of extractors* - one more place to edit per site.

### 4.11 Saving jobs: upsert by fingerprint
- **Chose:** The fingerprint from step 1 (source + apply URL, or title + company + location). If it's new → insert. If it exists and something changed → update in place (same id, so existing matches stay linked). Otherwise → unchanged. The result reports created / updated / unchanged.
- **Why:** No duplicates (brief), safe re-crawls, and later the matcher can re-score only jobs that were created or updated.

### 4.12 Enrichment shared by all extractors
- **Chose:** Extractors return only what the site shows. `enrich_job()` then fills in the rest:
  - turns a salary string into numbers
  - splits the description into required vs nice-to-have skills (step 3) and merges them with any tags the site gave
  - finds minimum years of experience
- **Why:** Each new site is less code, and every job gets the same handling, which makes scores fair across sources.

### Verified (step 4)
73 tests pass, all offline: the crawler talks to an in-memory fake website (`httpx.MockTransport`). Checked:
- **Fetch once:** a fragment link, a `utm` link and a link back to the start page still produce one fetch each.
- **robots.txt:**
  - disallowed paths are skipped
  - a `Crawl-delay: 2` makes the crawler wait 2s between requests
  - a missing robots.txt (404) allows everything
  - a robots.txt server error (5xx) blocks the whole host
- **Allow-list:** an off-site link and a redirect to a disallowed host are never requested.
- **Retries:**
  - a 429 waits for its `Retry-After` and then succeeds
  - a 500 is tried 3 times, then reported
  - a timeout is tried 3 times, then reported
- **Limits:** depth limit, page limit, and the 5 MB response cap.
- **One bad page never stops the crawl:** an extractor crash and an invalid job are logged and skipped.
- **Cancel and resume:** cancel stops between pages, and a resumed crawl doesn't re-fetch pages it already saw.
- **SSRF guard:** a crawl request for `169.254.169.254` or `*` is rejected.
- **Saving and enrichment:** created/updated/unchanged upserts, and salary, skills and experience are filled in.

---

## Step 5 — Site extractors, JavaScript mock site, headless browser

### 5.1 Static source: Fake Python Jobs (real public site)
- **Chose:** realpython.github.io/fake-jobs. The listing page only gives links; detail pages give the jobs.
- **Why:** The brief suggests it, it's built for scraping practice, and robots.txt is 404 (everything allowed; recorded in DATA_SOURCES.md). Taking jobs from detail pages gives us the description, which is where skills come from.
- **Alternative:** Also save a partial job from each listing card. That gives more jobs per page, but the same job would then be saved twice (partial, then full), making the "updated" counts confusing.
- **Weakness handled:** The descriptions are filler text, so enrichment now also takes skills **from the job title** ("Senior Python Developer" → Python). This applies to every source.

### 5.2 Dynamic source: our own JavaScript job board ("DevBoard")
- **Chose:** A small site in `mock_site/` (plain HTML + JS + a JSON data file) served by an `nginx` container. Pages are empty shells until JavaScript renders them after a short delay, like a real single-page app.
- **Why:** The brief requires one dynamic site in the demo. Scraping a real company's JavaScript site risks breaking their terms of service, gets blocked by bot protection, and could change on demo day. Our own site is legal, stable and offline-capable, and its realistic descriptions make the matching demo meaningful.
- **Alternatives:**
  - *quotes.toscrape.com/js* - a public JS practice site, but it has quotes, not jobs.
  - *A real job board* - more impressive, but has legal and stability risk.
  - *Server-rendered mock + Faker* - simpler, but then there's no JavaScript to demonstrate.
- **Generator:** `scripts/generate_mock_jobs.py` uses a **fixed random seed** (reproducible) and deliberately messy data (tag spellings, date and salary formats), so the demo shows normalisation doing real work. No Faker needed: role templates give more realistic job text than random words.
- **nginx instead of Python** for serving: it's the standard static file server, has zero code to maintain, and uses the official image directly (no build).

### 5.3 Headless browser: Playwright + Chromium
- **Chose:** Playwright's synchronous API with headless Chromium, wrapped in a `BrowserFetcher` that has **the same interface** as the HTTP fetcher. Retries, rate limit and robots.txt therefore apply to it unchanged.
- **How a page is read:** `goto(url, wait_until="networkidle")`, i.e. wait until the page has stopped making network requests for 500 ms, then take the rendered HTML.
- **Why Playwright:** The brief names it. It ships its own browser builds (no driver version mismatches), has a reliable network-idle wait, and lets us route every request.
- **Alternatives:**
  - *Selenium* - older, needs a separate driver, clunkier waits.
  - *Pyppeteer* - unmaintained.
  - *Splash* - an extra service in another language.
  - *Call the site's JSON API directly* (`data/jobs.json`) - fastest and the right trick on real sites when allowed, but it skips the "render JavaScript" path the brief wants to see.
- **Security:** Every request the page makes (scripts, XHR, iframes) goes through `context.route()`. Requests to non-allow-listed domains are aborted, so a page's JavaScript can't make our browser call internal services (the same SSRF rule as the HTTP fetcher). Images, fonts and CSS are skipped for speed.
- **Started lazily:** Chromium launches only when the first JavaScript page appears (it costs ~1s and ~150 MB), so static crawls never pay for it.

### 5.4 "Plain HTTP by default, browser only when needed": three layers
1. **The extractor declares it:** `needs_browser = True` (DevBoard). No wasted HTTP request.
2. **The crawler auto-detects it:**
   - **When it kicks in:** an HTTP page gives the extractor nothing, contains `<script>` tags, and has less than 250 characters of visible text. That looks like an empty JavaScript shell.
   - **What happens:** the page is re-fetched in the browser (counted as one page). The host is remembered, so its next pages go straight to the browser.
   - **Tested:** the static Fake Python Jobs page is *not* mistaken for a shell.
3. **The user overrides it:** `use_browser: true/false` on the crawl request.
- **If no browser is available** (Playwright not installed), the crawl logs a warning and continues with HTTP instead of failing.
- **Alternative:** Always use the browser - simpler, but 10-50x slower and heavier, and the brief explicitly says HTTP by default.

### 5.5 HTML parsing: BeautifulSoup with Python's built-in parser
- **Chose:** `BeautifulSoup(html, "html.parser")` with CSS selectors.
- **Why:** Readable selectors (`article.job-detail .company`), tolerant of messy HTML, and `html.parser` is built into Python (no native `lxml`, which could be blocked on this machine).
- **Alternatives:** *lxml* - faster, but native. *selectolax* - fastest, also native. *parsel/XPath* - powerful, less readable for reviewers.
- **`block_text()` helper:** Turns description HTML into one line per paragraph, list item or heading, so the section detection from step 3 ("Requirements" / "Nice to have" / "Benefits") still works after HTML is removed.

### 5.6 One Docker image based on Microsoft's Playwright image
- **Chose:** `FROM mcr.microsoft.com/playwright/python:v1.49.1-noble` for both API and worker, with the same version pinned in requirements.txt.
- **Why:** Chromium needs dozens of system libraries; the official image has them all, tested. One image keeps API and worker code identical (decision 1.13).
- **Trade-off:** The image is ~1.5 GB, even though only the worker needs a browser.
- **Alternatives:** *A separate slim API image* - smaller, but two Dockerfiles to keep in sync. *`playwright install --with-deps` in a slim image* - same size in the end, slower builds.

### 5.7 API checks the extractor before queuing
- **Chose:** `POST /tasks/crawl` picks the extractor at creation time, stores its name in the task, and returns **422** if no extractor handles the domain. `GET /tasks/crawl/extractors` lists the available ones (the UI will use it).
- **Why:** Fail fast with a clear message, instead of queuing a task that can only fail.

### Verified (step 5)
- **Live runs** through the real task path (create task → worker → database):
  - **Fake Python Jobs:** 6 pages over plain HTTP, 5 jobs, 0 errors, robots 404 → allowed.
  - **DevBoard:** 9 pages rendered in headless Chromium, 8 jobs.
  - **Normalisation:** messy tags became standard names, salaries became numbers (INR from LPA, EUR), "Excel" in the Benefits section was ignored, nice-to-haves were split out, and "Remote" set `is_remote`.
- **85 offline tests pass.** They use saved HTML (`tests/fixtures/`) captured from the real site and from Chromium, so no network or browser is needed. New ones cover:
  - **Fake Python Jobs:** the listing gives 100 detail links and drops the off-site "Learn" link; a detail page gives all fields and the expected skills.
  - **DevBoard:** the raw HTTP page is recognised as a JavaScript shell; the rendered listing gives 15 links plus pagination, and the last page has no "next"; a detail page gives all fields normalised; a missing job is handled.
  - **Extractor registry:** site files are discovered and picked by domain.
  - **Engine:** switches to the browser when it detects JavaScript and remembers the host; with no browser installed it degrades gracefully.

---

## Step 6 — Resume pipeline (upload → text → fields → candidate versions)

### 6.1 PDF library: PyMuPDF
- **Chose:** PyMuPDF (`fitz`) for opening, validating, extracting text **with positions and font sizes**, and rendering pages to images for OCR.
- **Why:** One fast library covers all four jobs, and it reports encryption, page count and repair status directly. It loaded fine on this machine despite Application Control.
- **Alternatives:**
  - *pdfplumber / pdfminer.six* - pure Python and good layout info, but slower, and pdfplumber needs pypdfium2 (native) to render pages for OCR.
  - *pypdf* - pure Python, but its text has no reliable reading order and it can't render pages.
  - *Apache Tika* - a Java service, heavy.
- **Licence note:** PyMuPDF is AGPL. That's fine for an assignment or an internal tool; a closed-source commercial product would need a commercial licence or pdfminer instead.

### 6.2 Upload checks, cheapest first, each with a user-facing message
1. **Empty file, or larger than 20 MB.** The API reads at most 20 MB + 1 byte, so an oversized upload is refused without being held in memory.
2. **Magic bytes:** the content must contain `%PDF-` near the start. The file name and the browser's Content-Type are not trusted, because both are set by the client.
3. **The PDF must open.** Encrypted → *"PDF is password-protected… upload an unlocked copy"*.
4. **At most 10 pages** (a CV is not a book; this also limits parsing cost).
5. **Every page must load.**
6. **Damaged content:** MuPDF silently *repairs* broken files. A repaired cross-reference table is harmless, but if MuPDF warns about damaged **page content** (e.g. "premature end of data"), we reject it as *"truncated or damaged"*. We found this with the truncated test file: MuPDF recovered only 222 characters, which would have created a half-empty candidate without any warning.
- **Stored file names are random** (`<uuid>.pdf`). The user's file name is kept only as a cleaned display label (`../../etc/passwd` → `passwd`), so path tricks are impossible.
- **Two-phase API:** these checks run **during the upload request**, so bad files are listed in the response immediately. Parsing runs in a background task (`resume` type), so a 50-file upload doesn't block the request. If every file is bad → 422 with the reasons.

### 6.3 Reading order: find the column gutter geometrically
- **Chose:**
  - **Read positioned lines:** every text line comes with its position and font size.
  - **Find the gutter:** an x position in the middle 60% of the page that at most 15% of lines cross, with at least 20% of lines on each side. If found, the page is two-column.
  - **Emit in reading order:** full-width lines above the columns, then the left column, a `<<COLUMN BREAK>>` marker, then the right column.
  - **Join table cells:** lines on the same row with a gap of 15pt or more are joined with ` | `, so table cells stay separable.
- **Why:** PDFs store text in drawing order, and our generator deliberately interleaves the columns. Naive extraction gave "CONTACT / Senior Frontend Engineer / email / PROFILE…". The gutter test is simple, explainable and has no tuning beyond three thresholds.
- **Alternatives:**
  - *PyMuPDF `sort=True`* - sorts by position but still reads straight across columns.
  - *pdfminer's layout analysis* - decent, but less predictable.
  - *ML layout models (LayoutParser, Docling)* - best on wild layouts, but large models and less explainable.
  - *Sending the PDF to an LLM* - strong, but resumes are PII leaving the machine, which breaks our guardrail.

### 6.4 The name comes from the biggest font
- **Chose:** The name is the line with the **largest font size in the top third of page 1**, if it looks like a name (2–4 capitalised words, no digits, @, URL or job words). If not, the first name-like line of the header.
- **Why:** In a two-column resume the name may not be the first line in reading order (the sidebar comes first), but it's almost always the biggest text. The fallback covers OCR text, which has no font sizes.

### 6.5 Sections by heading dictionary
- **Chose:** A line of 40 characters or fewer that matches a known heading ("Skills", "Technical Skills", "Work Experience", "Profile"…) starts a section. A column break resets to "header", so the right column's name and title aren't swallowed by the left column's last section (Education).
- **Alternatives:** Detect headings by bold or capital letters - more general, but noisier. An ML section classifier - needs training data.

### 6.6 How each field is found
- **Email:** regex, then the same `email-validator` check the schema uses. An invalid address becomes a warning, not a crash.
- **Phone:** regex, accepted only with 10–15 digits, so years ("2018 - 2020") and ids aren't mistaken for phones. Header and contact lines are searched first.
- **City:** a `Location:` label, else a known city (a gazetteer of about 40 cities with spellings like Bangalore → Bengaluru) in the header or contact lines.
- **Current title:** the headline under the name if it contains a role word (engineer, analyst…), else the role in the first Experience entry.
- **Skills:**
  - **Skills section items:** split on commas, pipes and bullets; labels like "Languages:" and table headers ("Category", "Tools") dropped; normalised by the taxonomy, with unknown skills kept.
  - **Plus prose:** known skills mentioned in the summary, experience and projects.
- **Years of experience:**
  - **From date ranges** in Experience, in three formats (`Jan 2020`, `01/2020`, `2020`, with "Present"/"Current"). **Overlapping jobs are merged** so they count once.
  - **Fallback:** "N+ years of experience" in the text.
  - **Why ranges first:** that's what the person actually did, whereas a stated number is often rounded up.
- **Education:** a degree pattern (B.Tech, M.Sc, MCA, Bachelor…), an institution pattern (University, Institute, IIT…), and the last year on those lines.
- **Fixed during testing:** "B.Tech in CS, IIT Bombay, 2019" kept the institution inside the degree, because the split only knew "University/College". It now splits on separators and uses the full institution pattern.
- **Why rules, not an ML/LLM parser:** every value can be traced to a line and a rule (the brief values explainability), it's deterministic for tests, it's free, and no PII leaves the server. **Trade-off:** less robust to unusual resumes than a large model.

### 6.7 OCR: Tesseract CLI, called directly
- **Chose:**
  - **When:** a page with fewer than 40 text characters **and** an embedded image counts as scanned.
  - **How:** render it at 300 dpi in grayscale and pipe the PNG to `tesseract stdin stdout --psm 3`. Tesseract's own layout analysis handles columns.
  - **Marked:** the candidate gets `parsed_with_ocr = true`.
- **If Tesseract isn't installed** (e.g. this Windows machine), the file **fails with a clear flag** *"Scanned (image-only) resume and OCR is not available on this server - flagged for manual review"*. The brief allows "OCR … (or flag them)". The Docker image installs `tesseract-ocr`, so OCR works there.
- **Why the CLI instead of pytesseract:** pytesseract needs Pillow (another native package) and only wraps the same CLI anyway.
- **Alternatives:**
  - *EasyOCR / PaddleOCR* - more accurate on photos, but they pull in PyTorch (GBs).
  - *Cloud OCR (Google Vision, AWS Textract)* - best quality, but sends PII to a third party.
  - *OCRmyPDF* - adds a text layer to the PDF; nice, but adds a dependency for the same result.

### 6.8 Who owns an uploaded resume
- **Candidate user uploads:** always their own profile. It's created and linked on the first upload, and later uploads become versions 2, 3…
- **Staff uploads:** matched by the email's keyed hash. Same person → new version; otherwise a new candidate.
- **The exact same file uploaded again** (same SHA-256) → skipped as a duplicate.
- **Every version keeps its full parsed snapshot.** The candidate profile mirrors the current version (`apply_version()` will also power rollback). The result reports **what changed**: skills added or removed, years before and after. The matching step will add score changes.
- **Guard:** the unique email hash can't be moved onto a second profile (it would collide); the existing owner keeps it.
- **Alternatives:** Match people by name (unreliable; many people share names), or by phone (formats vary too much).

### 6.9 Generated resumes with ground truth
- **Chose:** Faker + ReportLab generate 12 resumes in 4 layouts plus 3 broken files, with a fixed seed. The generator writes `ground_truth.json` with the exact values it used, and emails use the reserved `example.*` domains.
- **Why:** No real personal data, reproducible, and parsing accuracy can be **measured** against known answers. The `make eval` step will report it.
- **Honest limitation:** We designed these layouts, so 100% accuracy on them is a best case, not a claim about real-world resumes.

### Verified (step 6)
- **Field accuracy:** all 10 text resumes (one-column, interleaved two-column, table) match ground truth on name, email, phone, city, title, years (±1), every listed skill and education.
- **Failure handling:**
  - the 2 scanned resumes are flagged with the OCR-unavailable message (no Tesseract locally)
  - all 3 broken files are rejected with specific messages
- **115 tests pass, offline.** New ones cover:
  - upload checks: size, empty, page limit, display-name sanitising
  - reading order: two-column separation, table rows
  - OCR: the OCR path (with a stand-in OCR function) and the flagged path
  - parser units: overlapping-years maths, phone vs dates, skill labels, education splitting
  - versions: create → duplicate → new version with skill diff, and a candidate's own uploads
  - API batch: 3 accepted, 2 rejected, then the background task produces 2 created and 1 flagged
- **Not verified here:** real OCR text quality (Tesseract isn't installed on this machine). It will run in Docker.

### 6.10 Addendum - Tesseract installed locally, real OCR verified
- **Installed:** Tesseract 5.4.0 (UB-Mannheim Windows build, Apache-2.0 licence) with `winget install UB-Mannheim.TesseractOCR`. It isn't blocked by Application Control.
- **Finding the binary:**
  - **Chose:** `resolve_tesseract()` uses `TESSERACT_CMD` if it's on PATH (Docker/Linux), otherwise the standard Windows install folder (`C:\Program Files\Tesseract-OCR\`). The Windows installer doesn't add itself to PATH.
  - **Why not put the Windows path in `.env`:** docker compose reads the same `.env`, so a Windows path there would break OCR inside the Linux container.
  - **Alternative:** Ask every developer to edit their PATH - easy to forget, and a confusing failure when they do.
- **Results** on the 2 scanned resumes (about 0.7s each at 300 dpi):

  | Resume | Name, email, phone, city, title | Skills | Education | Years |
  |---|---|---|---|---|
  | Anamika Terry (Java dev) | all correct | all correct | correct | 5.5 vs 5, within tolerance |
  | Vasatika Matthews (junior analyst) | all correct | all correct | correct | first run: unknown instead of 0 |

- **Gap found and fixed:** A graduate with no dated jobs got "unknown" years. `find_years` now uses dated jobs, then a stated "N years of experience", then **0** if the resume says "recent graduate", "fresher", "entry-level" or "no experience". It still returns *unknown* (None) when there is no evidence either way, because "unknown" and "zero" mean different things to a reviewer.
- **Test bug found and fixed:** `extract_text`'s default OCR functions were bound when the module loaded, so a test that patched OCR as "unavailable" didn't take effect once Tesseract was really installed. The defaults are now looked up when the function is called.
- **New tests:** a graduate gets 0 years and a resume with no evidence gets unknown; and `test_real_ocr_on_scanned_resumes` runs real Tesseract on both scans. It's skipped automatically on machines without Tesseract, so the suite stays green everywhere. **118 tests pass**, including the 2 real-OCR ones.

---

## Step 7 — Matching engine (scores, explanations, re-matching)

### 7.1 A weighted sum of four simple parts
- **Chose:** `score = 70·required + 15·nice-to-have + 10·experience + 5·location`. Each part is a "fit" from 0 to 1, so the score is 0–100. The weights come from `ScoringWeights` and are **scaled so the maximum is always 100**, even if custom weights add up to something else (e.g. 1/0/1/0 → 50/0/50/0).
- **Why:** Every point can be traced to one rule, so the explanation can never disagree with the score, and a recruiter can check any number by hand. Required skills dominate because they are what an employer actually filters on.
- **Alternatives:**
  - *Embeddings / cosine similarity* between resume text and job text - catches paraphrases, but the number can't be explained ("why 0.73?") and it needs a model download.
  - *TF-IDF on the full text* - no model needed, but it rewards repeated words, not skills.
  - *A learned ranking model* - the best results with training data, which we don't have.
  - *An LLM judge* - good explanations, but slow, not deterministic, and resumes (PII) would leave the server.
- **Trade-off:** A skill is either there or not: "5 years of Python" and "used Python once" count the same. Skill level isn't extracted.

### 7.2 Required and nice-to-have fit = share of the job's list the candidate has
- **Chose:** fit = (skills matched) / (skills the job lists). Skills are compared with `skill_key`, so "Node.js" = "nodejs", and unknown skills still match when both sides wrote the same term.
- **Why:** Simple and fair across jobs with long and short lists: having 3 of 3 is as good as 6 of 6.
- **Alternatives:** *Jaccard similarity* (overlap / union) - also punishes the candidate for having **extra** skills, which is wrong: knowing more is not a minus. *Weighting skills by rarity* (IDF) - "Kubernetes" worth more than "Git"; fairer in theory, harder to explain.

### 7.3 Implied skills count at 75%, and are always labelled
- **Chose:** If the job needs Python and the candidate lists Django (taxonomy `[implies]`, followed in chains), Python counts as **0.75** of a skill and is shown as **"Python (implied by Django)"**. Implications only go one way: knowing Python doesn't mean knowing Django.
- **Why:** Someone who lists Django certainly writes Python, so calling Python "missing" would look wrong in the hand check. But they didn't claim it themselves, so it's weaker evidence than listing it. The label keeps the reasoning visible.
- **Alternatives:** *Full credit (1.0)* - simplest, but then listing a framework is as good as listing the language and the framework. *Half credit (0.5)* - too harsh for strong implications like Django → Python. *Ignore implications* - unfair misses (decision 3.9).
- **Seen in real data:** "JavaScript (implied by Express)", "CI/CD (implied by Jenkins)".

### 7.4 Edge case: jobs with missing skill lists
- **Chose:**
  - **No nice-to-have list:** its 15 points move to required (required is out of 85).
  - **No required list, but nice-to-have skills:** the 70 points move to nice-to-have (out of 85), with a note in the explanation.
  - **No skills at all:** 0 skill points, with the note *"job lists no skills, so no skill points can be given"*. The score is then at most 15.
- **Why:** Many ads have no "nice to have" section. Without moving the weight, a perfect candidate would be capped at 85 for those jobs and they would rank below worse matches for jobs that do have the section. For a job with **no** skills we can't show any fit, so it shouldn't rank above jobs where we can; giving it full skill points would put an empty ad at the top of everyone's list.
- **Alternatives:** *Give full points for an empty list* - everyone gets a free 15 (or 70) points, which inflates scores and ranks empty ads highly. *Skip jobs without skills* - hides them completely; we prefer to show them with an honest low score and note.

### 7.5 Experience fit: linear up to the minimum
- **Chose:** No minimum in the ad → 1 (everyone meets it). Otherwise `min(1, years / minimum)`: 2 years for a 4-year job = 0.5. **Unknown years count as 0**, and the explanation says "unknown years vs 4 required".
- **Why:** Linear is easy to explain, and being a bit short of the minimum shouldn't drop someone to zero, because ads often overstate requirements. More than the minimum adds nothing: no bonus for being over-qualified.
- **Alternatives:** *Pass/fail* - harsh: 2.9 years vs 3 gets nothing. *A penalty for over-qualification* - real recruiters sometimes do this, but it's a judgement call we don't want to bake in. *Treat unknown years as meeting the requirement* - rewards resumes we couldn't read.

### 7.6 Location fit: remote or same city
- **Chose:** Remote job → 1. Same city → 1. The job gives no location → 0.5 (unknown, neither a match nor a mismatch). Candidate city unknown or different → 0.
- **Same city** is checked with the resume parser's city list, so "Bangalore" matches "Bengaluru, Karnataka" and "Pune" matches "Hybrid - Pune office". A city not on the list is compared by the first part of the location as written ("Stewartbury, AA" → "stewartbury").
- **Why:** Only 5 points, so a simple rule is enough. Reusing the parser's list means both sides use the same spellings.
- **Alternatives:** *Distance in km with a geocoder* - more precise (Noida is near Delhi), but needs an API or a big offline dataset. *Country-level match* - too coarse for on-site jobs.

### 7.7 What is stored in `Match`
- **Chose:** One row per candidate × job pair (unique), with:
  - `score`
  - `matched_skills` (required and nice-to-have, implied ones labelled)
  - `missing_skills` (**required only**; missing nice-to-haves are in `breakdown.missing_nice_to_have`)
  - `breakdown`: points, maximum and fit per part, plus the inputs used (years, cities, counts) and notes
  - `explanation`: one paragraph built **only from the breakdown**
  - `previous_score`
- **Why every pair:** The brief says score every candidate against every job. With stored rows, "top 10 jobs for a candidate" and "top 10 candidates for a job" are simple `ORDER BY score DESC LIMIT 10` queries (ties broken by id, so the order is stable).
- **Why missing = required only:** "Missing" should mean "what stops you getting this job". Mixing in bonus skills would make every list look long.
- **Alternatives:** *Compute on every request, store nothing* - always fresh, but no score history for "62 → 81", and every page view repeats the work. *Store only the top 10 per candidate* - smaller, but then "top 10 candidates per job" can't be answered from the same rows.

### 7.8 `previous_score` only changes when the score changes
- **Chose:** On a re-score, if the new score differs, the old one is saved in `previous_score`. If it's the same, `previous_score` is left alone.
- **Why:** A candidate uploads a new resume → "Backend Developer: 5 → 75". A crawl the next day re-scores the same pair with no change. If we always overwrote `previous_score`, that crawl would turn the delta into "75 → 75" and the user's improvement would disappear (tested).
- **Alternative:** A full score history table - shows every change over time, but more storage and more to explain. One previous value is enough for the feature we promised.

### 7.9 When matching runs: a `match` task, queued automatically
- **Chose:** Matching is its own background task type (`match`), with three triggers:
  1. **Crawl:** the crawl remembers the ids of jobs it **created or updated** and queues a match task for just those jobs (all candidates).
  2. **Resume upload:** the resume task queues a match task for the candidates that were **created or got a new version** (all jobs). Duplicates are skipped.
  3. **On demand:** `POST /tasks/match` (staff only). An empty body re-scores everything; it can also take `candidate_ids` / `job_ids`.
- **Why a separate task, not inside the crawl/resume task:**
  - It shows in the task list with its own progress and logs ("Score change: candidate … / 'Backend Developer': 5 → 75").
  - If matching fails, the crawl or upload still counts as successful, and the match can simply be re-run.
- **Details:**
  - The task is queued **even if the crawl or upload is cancelled or fails half-way**, because the jobs/resumes saved so far are real and need scores.
  - A **resumed** crawl re-scores all jobs, because the ids saved before the crash are not in memory any more.
  - Commits happen once per candidate, and cancellation is checked between candidates, so a candidate is never left half-scored.
  - Logs use candidate **ids, not names** (names are personal data).
- **Alternatives:** *Score inside the crawl/resume task* - one task fewer, but a matching bug would fail the upload. *Database triggers* - automatic, but the scoring logic would have to live in SQL. *Re-score everything on every change* - simplest; fine at 800 pairs, wasteful at 100,000.

### 7.10 Stored scores always use the default weights
- **Chose:** The `match` task takes no weights. Custom weights (step 8 / UI sliders) will be applied **when reading**, by calling the same pure `score_match()` function on the fly.
- **Why:** If one recruiter's slider experiment re-wrote the stored scores, every other user would see different numbers and `previous_score` would show fake "changes" that came from weights, not from resumes.
- **Alternative:** Store scores per weight setting - correct, but multiplies storage for a demo feature.

### 7.11 `score_match()` is a pure function
- **Chose:** `matching/scoring.py` has no database code: it takes a candidate and a job (ORM objects or anything with the same attributes) and returns a `MatchResult`. `matching/engine.py` does the storing; `matching/task.py` is the background-task wrapper.
- **Why:** The scoring rules can be tested with plain objects in milliseconds, and the same function serves stored scores, on-the-fly custom weights and the `make eval` script.

### 7.12 Fix to the test setup
- **Found:** Two tests passed alone but failed in the full run. The test fixture restores the task-handler registry after each test. A handler module imported for the first time **inside** a test registered itself, was removed by the restore, and never registered again (Python imports a module only once). Later tests then got "No handler registered".
- **Fixed:** `conftest.py` now calls `registry.load_handlers()` once at start-up, so the saved registry always has every handler.

### Verified (step 7)
- **144 tests pass** (26 new), offline. New ones cover:
  - **Scoring:** perfect match = 100; no skill overlap = only experience + location points; half the required skills = 35 points.
  - **Implied skills:** 0.75 credit with the label, chains name the listed skill, a listed skill beats an implied one, implications only go one way.
  - **Skill comparison:** unknown skills match ignoring case and punctuation.
  - **Edge cases:** the weight moves when a skill list is missing, and a job with no skills gets 0 skill points.
  - **Experience:** scales down, is capped at full points, and unknown years count as 0.
  - **Location:** 7 cases (remote, spelling variant, "Hybrid - Pune", different city, unknown job location, unknown candidate city, a city not on our list).
  - **Weights and explanations:** custom weights are scaled to 100; the breakdown adds up to the score; the explanation names what's missing.
  - **Stored matches:** every pair is stored and ranked; a resume change sets `previous_score`; an unrelated re-score keeps it; a job-only re-score touches only those jobs.
  - **Task and API:** the `match` task runs through the worker path; `POST /tasks/match` is staff-only; a resume task queues a match only for changed candidates.
- **End-to-end on sample data** (throwaway script, not committed): the 66 DevBoard jobs from `mock_site/public/data/jobs.json` (through the normal enrichment) and the 12 sample resumes (including the 2 scanned ones, via real Tesseract).
  - **Speed:** 792 pairs scored in 0.19 s.
  - **Results:** every candidate's top 3 jobs are in their own role family (Java dev → Java jobs, ML engineer → ML jobs, Go dev → Go jobs, etc.).
  - **Sample:** the best candidate for "Backend Developer (Python)" is the Python/Django backend developer (85), far ahead of the next one (44).
- **Observations for the hand check:**
  - **Data analysts:** Robert Hamilton was shown as "missing Data Analysis" for BI analyst jobs. Fixed in 7.13. Vasatika Matthews' "missing Tableau" is correct: her resume doesn't list it.
  - **Jackson Brown and Stacey Waters (not fixed yet):** both have "ETL" in their parsed skills, which their resumes don't seem to claim. This may be a resume-parser false positive from step 6, to check in `make eval`.
- **Not verified:**
  - **Two workers matching the same pair at the same moment:** this could hit the unique constraint, and that task would fail and need a re-run. With one worker (our compose setup) it can't happen.
  - **Scale:** scoring is all pairs in Python; fine for thousands of pairs, but 10k candidates × 10k jobs would need pre-filtering by shared skills.

### 7.13 Follow-up: BI tools imply Data Analysis
- **Problem:** A senior data analyst listing SQL, Excel, Tableau and Power BI was shown as "missing Data Analysis" for BI analyst jobs (82.5). Anyone checking by hand would call that wrong: those tools exist to analyse data.
- **Chose:** Three taxonomy implications: **Tableau, Power BI, Looker → Data Analysis**. Like every implication, they count at 0.75 and show as "Data Analysis (implied by Power BI)".
- **Deliberately NOT added:**
  - **Excel → Data Analysis:** almost everyone lists Excel, including people who only use it for lists or budgets.
  - **Pandas → Data Analysis:** data engineers and ML engineers use Pandas without doing analysis work.
  - **Tableau ↔ Power BI:** they are different tools, and a job asking for one may really need it.
- **Why fix it in the taxonomy and not in the scoring code:** The scoring rules stay general. The knowledge "X implies Y" lives in one reviewable data file, as decided in 3.9.
- **Alternative:** Skip the fix and explain it in the hand check. That's honest, but the result looks like a bug to a reader.
- **Verified:**
  - **145 tests pass.** A new test checks that Power BI implies Data Analysis and that Excel does not.
  - **Sample data re-run:** Robert Hamilton's BI jobs went 82.5 → 95.6 and 77.5 → 90.6, now with 4 of 4 required skills. No other candidate's top 3 changed, except two Android jobs tied at 90 that swapped places.
- **Note on ties:** When two jobs have exactly the same score, the order is decided by job id. Ids are random, so the order is stable within one database but can differ between two fresh runs. If the README's hand check shows a tie, it should say so.

---

## Step 8 — REST API completion

### 8.1 Who can see what
| | Admin | Recruiter | Candidate |
|---|---|---|---|
| Search and open jobs | yes | yes | yes |
| Best candidates for a job | yes | yes | no (403): it shows other people's profiles |
| Search candidates | yes | yes | no (403) |
| Open one candidate, their matches and versions | any (audit-logged) | any (audit-logged) | only their own; anyone else's id gives 404 |
| Roll back a resume version | yes | yes | their own |
| Delete a candidate | yes | no | themselves (`DELETE /me`) |
| Export | yes, contact details only with `include_contact=true` | yes, contact details always masked | no |
| Retention purge, audit log | yes | no | no |
- **Why:** This follows "need to know". Candidates need jobs and their own data. Recruiters need profiles to do their job, so every time they open one it is logged. Bulk copies of contact details (exports) are the riskiest, so only an admin can make one, and only by asking explicitly.
- **404 instead of 403** for another candidate's id, as for tasks (2.3): a candidate can't find out which ids exist.
- **Alternative:** Let recruiters delete candidates too. That's practical, but deletion can't be undone, so we limited it to admins and the person themselves.

### 8.2 Lists never contain contact details
- **Chose:** Search results and match lists use `CandidateSummary`, which **has no email or phone field at all** (not even masked). Contact details appear only on the detail page (`GET /candidates/{id}`), and staff views of that page are audit-logged.
- **Why:** A list of 20 candidates doesn't need 20 phone numbers. Leaving the field out of the schema means no code path can leak it by accident. That's stronger than masking, because a masking step can be forgotten.
- **Alternative:** Masked contact details in lists. That's still a small leak (domain, last digits), and it adds nothing a recruiter needs.

### 8.3 Search: SQL filters, the same functions for lists and exports
- **Chose:** `queries.py` builds the filters once, and both `GET /jobs` and `GET /export/jobs` use them (the same for candidates), so an export always contains exactly what the list showed.
  - **`q`:** case-insensitive "contains" on title/company/description (jobs) or name/title/summary (candidates).
  - **`skill`:** can be repeated, and **all** given skills must match. It goes through the taxonomy first, so `skill=reactjs` finds React. For jobs it searches required and nice-to-have skills.
  - **`city`, `remote`, `source`, `min_years`:** simple filters.
  - **Pagination:** `limit`/`offset`, and the response has `total` for the UI's page count.
- **How the skill filter works:** the skill lists are stored as JSON text like `["Python", "Django"]`. We search that text for `"python"` **with the quotes**, so the whole item must match and "Java" doesn't find "JavaScript" (tested). User input is escaped, so `%` and `_` are literal characters and not LIKE wildcards (tested).
- **Alternatives:**
  - *Postgres full-text search or JSONB operators:* faster and smarter (word stems, indexes), but they don't work on SQLite, which we use for development and tests.
  - *A separate skills table* (one row per skill per job): the "proper" relational design with indexes, but more tables and joins to explain.
  - *Elasticsearch:* best search quality, but another service to run.
- **Trade-off:** the "contains" queries can't use indexes, so every search reads the whole table. That's fine for hundreds or thousands of rows; at a much larger scale we would add the skills table or Postgres JSONB indexes.

### 8.4 Match endpoints and custom weights
- **Chose:**
  - **Endpoints:** `GET /candidates/{id}/matches` (best jobs) and `GET /jobs/{id}/matches` (best candidates), with `limit` (default 10).
  - **Each row has:** a rank, the score, matched/missing skills, the breakdown, the explanation, `previous_score`, and a summary of the job or candidate, so the UI needs one request, not eleven.
  - **Custom weights:** add `w_required`, `w_nice`, `w_experience` and/or `w_location`. A weight you leave out keeps its default. The response then says `custom_weights: true`, and the list is scored **on the fly** with the same `score_match()` and **not saved** (decision 7.10). Such results have no `previous_score`, because there is no stored history for an ad-hoc weighting.
- **Why query parameters:** a GET with parameters can be bookmarked, shared and cached, and it suits the UI sliders. Changing the weights doesn't change any data, so it shouldn't be a POST.
- **Cost:** on the fly means scoring one candidate against every job (or the other way round). For 66 jobs that takes about a millisecond; for 100,000 jobs it would need pre-filtering.

### 8.5 Resume versions and rollback
- **Chose:**
  - **List versions:** `GET /candidates/{id}/versions`, newest first. Each version shows its parsed skills, years and title, so the UI can show what changed, plus `file_retained` (false after the retention purge).
  - **Activate a version:** `POST .../versions/{version_id}/activate` makes an older version current again with `apply_version()` from step 6, writes an audit entry and **queues a match task**, so the scores and the "81 → 62" deltas follow.
- **Rollback works after the PDF is purged,** because every version keeps its full parsed snapshot (tested).
- **Errors:** activating the current version → 409; a version that belongs to someone else → 404.
- **Alternative:** Re-parse the old PDF on rollback. That's pointless (the result is the same), and it's impossible once the file is purged.

### 8.6 Candidate self-service: `/me`
- **Chose:** `GET /me/profile`, `GET /me/matches` (custom weights allowed), `GET /me/versions`, `POST /me/versions/{id}/activate` and `DELETE /me`. A new version is uploaded with the existing `POST /resumes/upload` (one file for candidates).
- **Why:** The candidate's UI never needs to know or send their own candidate id. The `/me` endpoints are thin wrappers around the same service functions, so the rules are the same.
- **`DELETE /me` also deletes the login.** "Forget me" with a working account left behind would be half a deletion. Tested: afterwards the old token gets 401 and the password no longer works.
- **Before a first upload,** `/me/profile` answers 404 with *"No resume uploaded yet"*, so the UI can show an upload prompt.

### 8.7 Right to be forgotten: `DELETE /candidates/{id}` (admin)
- **Deletes:** the candidate profile, every resume version **and its PDF file**, and all their matches. It also unlinks any login that pointed to the profile. The response gives the counts.
- **Deleted explicitly in code** (matches with a DELETE statement, versions via the ORM cascade). We don't rely on database cascades, because SQLite has them turned off by default; this way it works the same on SQLite and Postgres (tested on SQLite).
- **The audit entry holds only the candidate id,** no name or email, so the audit log itself doesn't keep the personal data we just deleted.
- **A file that can't be deleted** (e.g. locked on Windows) is logged and skipped. The data deletion still finishes, and the retention purge removes leftover files later.
- **Known gap:** the task history still shows the original **file names** of uploads (e.g. `01_stacie_curtis_one_column.pdf`) in the resume task's parameters, results and logs, and file names often contain the person's name. A full solution would scrub those entries too. This is listed as a limitation.

### 8.8 Exports: CSV and JSON
- **Chose:**
  - **Endpoints:** `GET /export/jobs`, `/export/candidates` and `/export/matches` with `format=csv|json`, sent as a download (`Content-Disposition: attachment; filename="jobs-2026-12-04.csv"`).
  - **Lists in cells:** joined with "; ".
  - **Match table:** each candidate's top N jobs (default 10), with rank, score, previous score, matched/missing skills and the explanation. That's the brief's "top-10 match table" and will also feed `samples/`.
  - **Every export is audit-logged** with the format, the row count, and whether contact details were included.
- **CSV injection protection:** a cell that starts with `=`, `+`, `-` or `@` gets a leading apostrophe. Job titles come from websites, so they're untrusted, and a title like `=HYPERLINK("http://evil", ...)` would otherwise run as a formula when a recruiter opens the CSV in Excel (tested). Numbers are left alone, so negative numbers stay numbers.
- **UTF-8 with a BOM** at the start, so Excel shows characters like ₹ and é correctly instead of garbage.
- **Contact details** are masked in candidate exports unless an admin adds `include_contact=true` (recruiter → 403).
- **Alternatives:**
  - *Excel files (.xlsx):* nicer formatting, but needs openpyxl, and CSV is what the brief asks for.
  - *Streaming rows instead of building the file in memory:* needed for very large exports; ours are small.
  - *Exports as background tasks:* right for huge files, more moving parts.

### 8.9 Retention: raw PDFs deleted after `RAW_PDF_RETENTION_DAYS` (default 90)
- **Chose:** `purge_raw_files()` deletes the raw PDF of every version older than the retention period and sets its `stored_path` to empty. **The parsed data stays,** so matching, history and rollback keep working. It also deletes uploaded files that never became a version (their parsing failed) once they are **7 days** old.
- **When it runs:** The worker runs it **every hour** (and once at start-up), next to the existing stale-task check. A failure there is logged and never stops the worker. Admins can also run it now with `POST /admin/retention/purge` (optionally `?days=0` for the demo), which is audit-logged.
- **Why keep the parsed data:** The raw PDF is the most sensitive copy (full layout, photos, everything), and we only need it for re-parsing, which we don't do. The parsed fields are what the product uses.
- **Why 7 days for failed uploads:** These files have no version and nobody can see them, so keeping them 90 days helps no one. They can't be deleted immediately, because a queued upload task might still need its file if the worker was down; 7 days covers that.
- **Alternatives:**
  - *A `purge` task type in the task queue:* visible in the task list, but it adds a task row every hour.
  - *A cron container:* one more service.
  - *Delete the PDF right after parsing:* the most private choice, but then a parser bug fix couldn't be re-applied to existing resumes during the retention window.

### 8.10 Audit log viewer
- **Chose:** `GET /admin/audit` (admin only), filterable by `action` and `target`, newest first.
- **What is logged so far:** create_user, view_candidate, activate_version, delete_candidate, delete_account, export_jobs, export_candidates, export_matches, retention_purge.
- **Why:** An audit log nobody can read only helps after the fact. This makes the guardrail visible in the demo and the UI.

### Verified (step 8)
- **159 tests pass** (14 new in `tests/test_api.py`), offline, on SQLite. They cover:
  - **Job search:** text search, a synonym skill (`reactjs`), "Java" not matching "JavaScript", several skills required together, city, remote, `%` taken literally, pagination, and 401 without a login.
  - **Job detail:** a candidate can open a job; an unknown id gives 404.
  - **Best candidates for a job:** staff only, ranked, no contact details in the list. Custom weights re-rank on the fly; all-zero weights give 422.
  - **Candidate search:** staff only, no email or phone fields, and the skill, `min_years` and text filters.
  - **Candidate detail:** staff see contact details and the view is audit-logged; a candidate sees their own profile and gets 404 for someone else's.
  - **Candidate matches:** `previous_score` is returned, and `limit` works.
  - **Versions and rollback:** versions list newest first; activating v1 changes the profile and queues a match task; 409 on the current version; 404 for someone else's version.
  - **Delete:** recruiter → 403; the admin's delete removes the profile, versions, PDF files and matches, and unlinks the login; the audit entry holds only the id.
  - **`/me`:** 404 before an upload; 403 for staff; profile, matches, versions and rollback work; `DELETE /me` removes the profile and the login (old token → 401, the password no longer works).
  - **Exports:** jobs as CSV with the formula cell made safe, lists as "a; b" and a download header; JSON with filters; candidates masked by default, recruiter `include_contact` → 403, admin gets the real values; audit targets checked; the match table has top N per candidate.
  - **Retention:** only the 200-day-old PDF is deleted; an orphan older than 7 days is deleted and a fresh one kept; `file_retained` turns false; rollback still works after the purge; the audit entry is written.
- **OpenAPI:** `/openapi.json` generates, and every new endpoint appears in `/docs`.
- **Not verified:**
  - **Postgres:** Docker isn't installed, so the skill filter (casting JSON to text) and `NULLS LAST` sorting are tested only on SQLite. They are standard SQL that Postgres supports, but they must be checked in step 10.
  - **The worker's hourly purge:** only the function and the admin endpoint are tested, not the timer in the worker loop.

---

## Step 9 — Web UI

### 9.1 Plain HTML + JavaScript modules, no framework and no build step
- **Chose:** `ui/public/` holds `index.html`, `styles.css`, and JavaScript split into native ES modules (`<script type="module">`): `api.js`, `dom.js`, `nav.js`, `components.js`, and one file per page in `js/pages/`. Browsers load the modules directly; nothing is compiled.
- **Why:** Node isn't installed on this machine (decision 1.14), and the brief says a simple UI is fine. Every line runs exactly as written, so there's nothing hidden to explain. Modules still give a clean split into files with `import`/`export`, which a single big script wouldn't.
- **Alternatives:** *React/Vue + Vite* - components and state handling, but needs Node and a build. *htmx + server templates* - very little JavaScript, but moves HTML rendering into the API. *One `app.js` file* - simpler to serve, but it would be ~1,000 lines in one file.

### 9.2 Pages and routing
- **Pages:** login and candidate sign-up; tasks (start a crawl, "re-match all", task list); one task's live progress and log; resume upload; jobs search and job page (best-fit candidates for staff); candidates search and candidate page (best jobs, resume history, rollback, delete); candidate self-service (`#/me`); admin (retention purge, audit log).
- **Hash routing** (`#/jobs/abc`): the web server only ever serves `index.html`, yet every page has a URL that works with bookmarks, refresh and the back button. Search filters are kept in the URL too (`#/jobs?q=python&skill=docker`).
- **Pages by role:** a page the user's role can't open sends them to their home page. This is only for convenience: **the API enforces the real rules** (steps 2 and 8), so editing the JavaScript gains nothing.
- **Alternative:** History-API routing (`/jobs/abc`) - nicer URLs, but every path needs a server fallback rule.

### 9.3 Security in the browser
- **Untrusted text is never parsed as HTML.** Job text comes from crawled websites and candidate data from uploaded PDFs. Every page is built with a small `h()` helper that inserts data with `textContent`, never `innerHTML`. A title like `<img src=x onerror=alert(1)>` is shown as text and never runs.
- **Links from data are only clickable if they are http(s).** `safeLink()` turns a scraped `javascript:` apply URL into plain text, and external links open with `rel="noopener noreferrer"`.
- **Strict Content-Security-Policy** (nginx, and the dev server too): scripts, styles and API calls only from our own origin; no inline scripts and no third-party code; the page can't be put in a frame. This is the second line of defence if an XSS bug ever slipped in. One consequence: the progress bar sets its width with `element.style`, because a `style="..."` attribute is blocked.
- **The login token is kept in `sessionStorage`.**
  - Why: it disappears when the tab closes, and it's sent only when our code adds it, so there's no CSRF as there would be with an automatic cookie.
  - Trade-off: any script running on the page could read it. The CSP and the no-`innerHTML` rule are what protect against that.
  - Alternative: an httpOnly cookie, which scripts can't read but which needs CSRF protection and API changes.
- **Destructive actions** (delete a candidate, delete my account, rollback, retention purge) ask for confirmation, and the message says what will be lost.

### 9.4 Same origin: nginx serves the UI and forwards `/api/*`
- **Chose:** The `ui` service (`nginx:1.27-alpine`, port **3000**) serves `ui/public/` and forwards `/api/...` to `http://api:8000/...`.
  - `ui/nginx.conf` sits outside `public/`, so the config file itself isn't served.
  - The upload size limit is raised to 1.1 GB (50 files × 20 MB), and uploads are streamed to the API instead of being buffered in nginx.
  - JS and CSS are sent with `Cache-Control: no-cache`, so users always get the newest code after an update.
- **Why:** The page and the API share one origin, so no CORS configuration is needed and the token is never sent to another host. The same official nginx image as the mock site, configured with one file and no custom build.
- **Alternatives:** *FastAPI serving the static files* - one service fewer, but mixes the UI into the API process. *CORS from a separate origin* - more configuration, and a mistake there can open the API to other sites.

### 9.5 Live updates by polling
- **The task list** refreshes every 2 seconds, but only while some task is queued or running.
- **A task page** asks every second for the task and only the **new** log lines (`?after_id=`). It stops when the task ends and keeps the scroll at the bottom while you're watching. DEBUG lines are hidden unless you tick the box.
- **After an upload or rollback,** the page waits for the parse task and then the match task it queued, then reloads the scores.
- **Leaving a page** stops its polling.
- **Why:** This is decision 2.12 applied in the browser: simple, works through any proxy, and each request is tiny.

### 9.6 Weight sliders
- **Chose:** Four sliders (0–100, steps of 5) on the candidate page, the job page and `#/me`, in a collapsible panel. Moving one re-asks the API with `w_*` parameters (decision 8.4) after 350 ms of no movement. A yellow note then says the list is scored on the fly and not saved. "Reset" goes back to the stored scores, which have their score history.
- **Why:** This is the brief's "adjust weights". Stored scores never change (decision 7.10).

### 9.7 How a match is shown
- **Score badge:** green 75 or more, amber 50 or more, grey below. After a resume or job update it shows "▲ from 85.0" / "▼ from …" (`previous_score`).
- **Skill chips:** matched skills are green, implied ones have a dashed border ("Python (implied by Django)"), missing required skills are red, missing nice-to-haves are beige.
- **Under the chips:** the points per part ("required 70/70 · nice 15/15 · experience 7.4/10 · location 5/5") and the full explanation sentence.

### 9.8 Exports from the browser
- **Chose:** The export buttons fetch the file with the token, then save it through a temporary blob link. A normal `<a href>` can't send the `Authorization` header.
- **Contact details:** only admins see the "include email/phone" box on the candidates page. The match-table button exports the top 10 per candidate as CSV.

### 9.9 Running it without Docker: `scripts/dev_ui.py`
- **Chose:** A ~80-line standard-library server that does what nginx does: serves `ui/public/` on port 3000 (with the same CSP) and forwards `/api/*` to `http://127.0.0.1:8000`.
- **Windows detail:** It forces `.js` to be served as `text/javascript`, because Windows can map `.js` to `text/plain` in the registry, and browsers refuse to load ES modules served like that.
- **`.claude/launch.json`** (a local config for the AI assistant's preview tool; not in the repo): starts the API (uvicorn), the DevBoard mock site (`python -m http.server 8080`) and this UI. The worker runs with `python -m app.worker` (set `PYTHONPATH=backend` first).
- **Why:** Docker isn't installed yet, and the UI had to be tested against a real API now.
- **Alternative:** CORS on the API plus opening the files directly. That would need different code for development and for Docker.

### 9.10 Bug found while testing: output schema re-ran the input validators
- **Found:** `JobOut` inherited from `JobIn`, so **every response** re-ran the input validators (cleaning text, normalising skills, checking URLs). A test job stored with a `javascript:` apply URL then made `GET /jobs/{id}` fail with HTTP 500 instead of showing the job.
- **In practice:** every job enters through `JobIn`, so such a value can't normally be stored. But re-validating on output is wasted work and fragile.
- **Fixed:** `JobOut` is now a plain output model (`JobSummary` plus description, job type, source URL and created date). A new test checks that an odd stored value is returned, not a 500; the UI then refuses to make it a link.

### Verified (step 9)
Tested in the browser pane against the real stack running locally: API on SQLite, worker, DevBoard on :8080, UI dev server on :3000.
- **CSP and modules:** the pages load with the strict CSP; the ES modules load, and the console shows no CSP errors.
- **Login:** works for the recruiter, admin and a candidate, and logout works. A candidate who opens `#/candidates` or `#/admin` is sent back to `#/me`.
- **Crawl:** started from the form against `http://localhost:8080/`. The live progress bar and log stream updated while Chromium rendered pages; the result was 30 pages and 28 jobs, and a match task was queued automatically.
- **Upload:** the 12 sample resumes and 3 broken files went through the same `/api/resumes/upload` endpoint the UI uses, via the proxy. 12 were accepted, the 3 broken ones rejected with reasons, then parsed (2 by OCR) and matched. Sent with a script, because the browser pane can't use the OS file picker.
- **Candidates:** search with a skill filter taken from the URL; the OCR tag shows, and there's no contact data in the list. The candidate page shows contact details, and the audit log then contains `view_candidate`.
- **Weight sliders:** required = 0 re-ranked the list on the fly, with the "not saved" note and the new maximums.
- **Score changes:** a second resume version for a test candidate account (Kubernetes, AWS, Go added) showed changes like "▲ from 33.3" → 83.8, the v2 profile, and both versions in the history.
- **Job page:** best-fit candidates, with "▲ from 85.0" for the updated candidate.
- **Hostile job** (HTML/script in the title and company, a `javascript:` apply URL): shown as text with no script run; the apply link isn't clickable; its CSV cell starts with `'`.
- **Exports through the proxy** (script): CSV headers and file name; contact masked for the recruiter; the match table has 12 × top 3 = 36 rows.
- **Admin page:** the audit log loads with its filter.
- **160 tests pass** (1 new).
- **Not verified:**
  - **Buttons that open a confirm dialog** (rollback, delete, purge) weren't clicked in the browser; the endpoints behind them are covered by the step 8 tests.
  - **The blob download in the browser:** the export endpoints were checked with a script instead, so no file was saved to the machine.
  - **Uploading through the file picker or drag and drop:** the same endpoint was used from a script.
  - **The nginx `ui` container:** Docker isn't installed. It needs testing in step 10, including the 1.1 GB upload limit and the CSP header from nginx.
  - **Mobile layout:** only a basic responsive rule exists; it wasn't tested on a phone-sized screen.

## Step 10 — Docker end to end

### 10.1 Test the whole stack through the UI proxy, with a script
- **Chose:** After `docker compose up`, a check script (kept outside the repo) talked only to `http://localhost:3000/api`, the same path the browser uses. Every API call therefore also tested the nginx proxy. Then one browser check, because only a real browser reports CSP violations.
- **Why:** It repeats the same ~30 checks after every fix, and it tests exactly what a reviewer will run.
- **Alternative:** Clicking through the UI by hand. That's slower, can't be repeated exactly, and the browser pane can't use the OS file picker anyway (decision 9.9).

### 10.2 Bug found: api and worker created the tables at the same moment
- **Found:** Both `api` and `worker` call `init_db()` (`create_all`) when they start, and compose starts them together. On Postgres, two processes running `CREATE TABLE` / `CREATE TYPE` at once can collide. A test inside the container started 6 processes at the same moment on an empty database: **without a fix, 5 of 6 crashed** with `duplicate key value violates unique constraint "pg_type_typname_nsp_index"`. That's what `api` or `worker` could hit on a first start, at random. It didn't happen on our first real start, because it depends on timing.
- **Chose:** `init_db()` first takes a **Postgres advisory lock** (`SELECT pg_advisory_xact_lock(7310001)`) in the same transaction as `create_all`. The second process waits; when it gets the lock, the tables already exist and `create_all` skips them. The lock is released automatically at the end of the transaction. SQLite skips this.
- **Verified:** The same 6-process test **with** the lock: 6 of 6 succeeded, twice in a row.
- **Alternatives:**
  - *Only the api creates tables, and the worker waits for an api healthcheck.* That works too, but needs a healthcheck and leaves the worker unusable alone.
  - *A separate one-off "migrate" service.* That's the usual answer with Alembic, but it's one more container and we have no migrations (known limitation).
  - *Restart until it works.* `restart: unless-stopped` would eventually recover, but it hides a real race and leaves a scary error in the logs.

### 10.3 One image for api and worker
- **Found:** `api` and `worker` both had `build: ./backend`, so compose built and stored **two identical images** (~3.9 GB each on disk) and showed two builds.
- **Chose:** Both services keep `build: ./backend` and get the same `image: job-matcher-backend`. Compose builds once and both containers use the result.
- **Why `build` stays on the worker too:** With only `image:` on the worker, a clean `docker compose up` first tries to **pull** `job-matcher-backend` from Docker Hub and prints `pull access denied` (the image does exist after the build, so it still worked). A reviewer would see a red error on their first run. Tested both versions from a clean state (containers, volumes and images removed).
- **Also:** The `api` service now has `restart: unless-stopped`, like the worker, so a crash at startup (e.g. the database restarting) doesn't leave it down.

### 10.4 `.dockerignore` for the backend
- **Chose:** `backend/.dockerignore` excludes `data/` (the local SQLite DB and uploaded resumes), `tests/`, caches and `requirements-dev.txt`.
- **Why:** The Dockerfile only copies `app/`, so these never reached the image. But without the ignore file, Docker still sent them to the build engine on every build. That's real people's data in our test runs (a privacy rule from step 1), and it's slower.

### 10.5 `.env` with real keys
- **Chose:** For the test, `.env` was made from `.env.example` with a newly generated Fernet key and a random `SECRET_KEY`. `.env` is in `.gitignore`.
- **Note for the README (step 13):** If someone copies `.env.example` without changing the keys, the app still works, because the PII key falls back to a key derived from `SECRET_KEY` (decision 1.8, `crypto._fernet`). But the README must say to generate real keys, and show the one-line command from `.env.example`.

### Verified (step 10)
Docker Desktop 4.101 (engine 29.10, compose 5.8) on this Windows 11 Home machine. Checks ran twice: on the first start, and again after `docker compose down -v` and removing the images (a fully clean state).
- **Build:** the first build took ~12 minutes (mostly downloading the 758 MB Playwright base layer). After that, rebuilds use the cache. The image is **3.86 GB** on disk (Chromium + Tesseract), larger than the ~1.5 GB guessed earlier.
- **Start:** all 5 services run; `db` is healthy before api/worker start; the demo admin and recruiter are seeded; logs mask the emails (`a***@example.com`).
- **Dynamic crawl from the worker:** `http://mock-site/` gave 49 pages, all rendered by Chromium **inside the container**, and 45 jobs, with no errors.
- **Static crawl from the worker over the internet:** Fake Python Jobs gave 30 pages, 29 jobs; robots.txt 404 = allowed, 1 request per second.
- **Upload through the nginx proxy:** the 12 sample resumes plus 3 broken files in one request. 12 accepted, the 3 broken ones rejected with clear reasons (corrupt, encrypted, not a PDF).
- **OCR in the container:** both scanned resumes (Anamika Terry, Vasatika Matthews) were parsed with Tesseract (`ocr_used: 2`).
- **Big files:** a 15.2 MB PDF went through the proxy. A 23 MB file got a clean `422` with "File is larger than 20 MB", not an nginx `413`.
- **Matching:** 888 pairs (12 × 74 jobs) scored automatically after the upload. Stacie Curtis's top 3 are Senior Python Developer jobs (97.4 / 95.0 / 94.2), and that job's best candidate is Stacie (97.4), far ahead of the next (39.0).
- **Postgres-specific queries (open point from step 8):**
  - The skill filter (`CAST(json AS VARCHAR) LIKE`) works: `python` → 20 jobs, the synonym `reactjs` → 7, the candidate skill filter → 6, and input with `"` and `%` doesn't break it.
  - `NULLS LAST`: one job's date was set to NULL directly in Postgres. It was then last of 74 (Postgres puts NULLs first in `DESC` order by default, so this sort rule matters there). Then the date was put back.
- **Proxy and headers:** the UI page has the strict CSP, `X-Frame-Options: DENY` and `nosniff`; `/api/health` works through the proxy.
- **Exports and audit:** the CSV match export through the proxy has 131 lines, with a BOM and the right content type; the audit log records the export.
- **Browser (in-app browser pane):** login as the demo admin, the candidate list, and Stacie's profile with best-fit jobs all work in the Docker stack. **No console errors**, so the CSP blocks nothing the UI needs.
- **160 offline tests pass.**
- **Not verified:**
  - The README's 3-command setup **from a fresh clone**: no Git repo yet. Done in step 13 once the README exists.
  - Running on Mac/Linux (only this Windows machine).
  - The 1.1 GB total-upload limit with many files at once (one 15 MB file was tested).
  - The step 9 items still open: confirm-dialog buttons, the blob download saving a file, file picker / drag and drop, mobile layout.

## Step 11 — Offline evaluation (`make eval`)

### 11.1 One offline script that calls the real code
- **Chose:** `scripts/eval.py` (run with `make eval` or `python scripts/eval.py`). It calls the same functions the API and worker use (`extract_text`, `parse_resume`, `enrich_job`, `JobIn`, `score_match`), with no database, Docker or internet. It writes `eval/REPORT.md` (tables plus **every** difference, for people) and `eval/results.json` (numbers). The metric functions live in `backend/app/evaluation.py`, so the unit tests check them like other code.
- **Fixed date:** parsing uses the resumes' generation date (2026-12-01) for "until Present", so the years don't change when the script runs on another day.
- **Regression gate:** the script exits with code 1 if a number falls below its minimum (`MINIMUMS`, set a little under today's results). CI (step 14) can use that.
- **Why:** The brief asks for evidence that matching works. One command that anyone can repeat is stronger than a hand-made table.
- **Alternatives:** *Evaluate through the API on the Docker stack* - more end to end, but slow and not repeatable offline. *Notebook* - nice charts, but harder to run in CI and to review.

### 11.2 Not RAGAS
- **Chose:** Classic metrics: precision / recall / F1 for extraction, Precision@3 and NDCG@10 for ranking.
- **Why:** RAGAS scores LLM answers against retrieved context (faithfulness, answer relevance). This system generates no text with an LLM: it extracts, normalises and scores. (This was agreed at the start.)

### 11.3 What is compared against what
- **Parsing:** the 12 sample resumes vs `samples/resumes/ground_truth.json`, field by field and per layout.
  - Years count as correct within ±1 year. The ground truth is a whole number, but the generated date ranges start in a random month, so the real span is 0–11 months longer.
  - Phone numbers are compared as digits only.
  - Skills on both sides go through the taxonomy (`k8s` = `Kubernetes`), as everywhere in the project.
  - The 3 broken files must be rejected by `validate_pdf_bytes`.
- **Skill extraction, two sets:**
  - **20 hand-written ads** (`eval/job_descriptions.json`), each built around a trap: "excel at" (the verb), "ready to go", AWS under Perks, "No Java needed", React Native vs React, `k8s`/`IaC`/`Postgres`, a one-letter `C`, "Minimum / Preferred qualifications", tools the taxonomy doesn't know. Labels were written **before** running the extractor on them.
  - **66 DevBoard ads.** The correct answer is read back from the generator's fixed sentences ("Strong knowledge of X" = required, "Familiarity with X" / "X is a plus" = nice-to-have, nothing under Benefits). This is measured twice: description text only, and the full pipeline (tags + title + text), which is what really gets stored.
- **Ranking:** 12 candidates × 66 DevBoard jobs, scored by `score_match()`. Each candidate is run twice: as parsed from the PDF, and as their ground-truth profile.

### 11.4 Relevance labels by role family (not 792 single pairs)
- **Chose:** `eval/relevance.json` puts each of the 36 DevBoard job titles into one of 11 role families, and gives each candidate a grade per family: 2 = the job they want, 1 = related, 0 = not a fit. One extra rule a recruiter would use: a job titled "Senior ..." is one grade lower for a candidate with under 3 years.
- **Why:** 48 decisions that a person can check, instead of 792 pair labels. The labels never look at skills or scores, so they're an independent check of the scorer.
- **Why the seniority rule:** Without it, every method, including plain skill overlap, scored 100% Precision@3, so the test couldn't tell anything apart. With it, the test can see experience.
- **Trade-offs:** It's coarse. It ignores city. Within a family, all jobs count the same.
- **Alternatives:** *Label every pair* - most precise, too much work for 12 people. *Use the system's own scores as truth* - circular, measures nothing.

### 11.5 Baselines
- **Chose:** Each ranking is compared with a **random order** (average of 500 shuffles; the floor) and with **skill overlap only** (Jaccard of the candidate's and the job's skills, which is what a naive matcher would do).
- **Why:** A number like "NDCG 0.95" means little on its own. The baselines show what part of it comes from the scorer.

### 11.6 Findings, and the fixes made
**First run (before any fix):**
- **Parsing:** 84/84 fields; skills precision 94.2%, recall 100%.
- **Hand ads:** F1 95.8% (precision 97.6%, recall 93.9%).
- **DevBoard full pipeline:** F1 99.0%.
- **Ranking (family labels only):** 100% Precision@3, the same as the skill-overlap baseline.

**Extraction bugs found by the hand ads, and fixed** (general rules, each with a unit test; none of them special-cases a test ad):

| Problem | Example | Fix |
|---|---|---|
| A verb read as a skill | "You will **excel** at building relationships" → Excel | `Excel` added to the case-sensitive words in `taxonomy.toml` (like Go, Rust, Swift). In a skills list, "excel" still works. |
| Negation ignored | "**No Java or PHP** experience needed" → Java, PHP | `job_text.py`: the part "no/without ... needed/required/necessary" (max 60 characters) is skipped. The rest of the sentence still counts ("... we're a pure Python shop" → Python). |
| "is a plus" worked per line, not per sentence | "We use Rust, C, and some Lua. Embedded Linux is a plus." → all four nice-to-have | Lines are split into sentences (". " + capital letter, so `Node.js`/`.NET` aren't split). |
| Ambiguous words missed | "with **Go** is a plus", "k8s and **Helm** in production" | The context rule needs a list word before AND after the word. Added `is / in / for / on` as allowed words after. A list word must still come before, so "ready to go in" still doesn't match. |
| Messy tag not normalised | DevBoard tag `TS` stayed "TS" | Alias `ts` → TypeScript (case-sensitive, list context only in free text). |

**After the fixes** (final numbers, in `eval/REPORT.md`):
- **Hand ads:** F1 **97.3%** (precision **100%**, recall 94.7%); minimum years 20/20.
- **DevBoard full pipeline:** F1 99.3% (recall 100%).
- **Parsing:** unchanged, 84/84 fields.
- **Honest note:** the hand ads were then "seen" data, so their after-fix numbers are optimistic. DevBoard confirmed the Go fix independently (job #38).

**Left as known limits (not fixed, to avoid tuning to the test):**
- **Tools the taxonomy doesn't know:** ArgoCD, Entity Framework, Combine, Core Data.
- **Wording variants:** "run load tests" isn't "Load Testing", and "automated UI tests" isn't "Test Automation".
- **Role skills from a job title:** "Junior Data Analyst" isn't read as needing Data Analysis.
- **DevBoard intro sentences:** tools named there ("run our Kubernetes platform", "work with designers in Figma") count as required, while the generator meant them as background. A human would probably agree with the extractor.

**The open "ETL" point from step 7 is closed.** It's not a parser bug: the generated resumes really contain bullets like "Built **data pipelines** using Android and Java", and the taxonomy maps "data pipelines" → ETL. The odd part is the generated text, not the parser.

**Ranking (with the seniority rule):**

| Ranking by | Precision@3 | NDCG@10 |
|---|---|---|
| `score_match()`, parsed resumes | 97.2% | 0.949 |
| `score_match()`, ground-truth profiles | 94.4% | 0.948 |
| Skill overlap only | 97.2% | 0.936 |
| Random | 8.7% | 0.148 |

- **On this data the scorer beats skill overlap only a little** (NDCG 0.949 vs 0.936; same Precision@3). DevBoard jobs are clean role templates, so skills alone separate them. Said openly in `eval/README.md` and the README.
- **Experience weighs too little.** Vasatika Matthews (0 years) gets "Senior Product Analyst" (60.0) as her 3rd job. Experience is only 10 points, and she matches its skills. **Not changed:** tuning the weights on the same 12 labelled candidates would make the numbers meaningless. It's a README limitation and a possible next step (e.g. a stronger penalty when the candidate is far below the minimum years).
- **Parsed profiles rank better than ground-truth profiles.** The parser's "extra" skills come from the resume text. Chelsea Dalal's ground-truth profile lacks "Machine Learning", so "Senior Applied Scientist" enters her top 3. The skills that lower parsing *precision* help *ranking*.
- **The other direction:** for all 64 jobs that have a fully suitable candidate, that candidate is ranked first. 2 senior jobs (Senior Applied Scientist, Senior QA Automation Engineer) have only junior candidates in their family, so they're reported separately rather than counted as errors.

### Verified (step 11)
- `python scripts/eval.py` runs offline in about 3 seconds (OCR included), writes `eval/REPORT.md` and `eval/results.json`, and exits 0 (all numbers above their minimums). Tesseract is installed here, so the 2 scanned resumes were included.
- **174 tests pass** (14 new: 8 for the metric functions with hand-computed NDCG, 6 for the extraction fixes).
- **Not verified:**
  - `make eval` with real `make` (not installed on Windows; the script itself was run).
  - The eval on Linux/CI (step 14), or without Tesseract (the skip path exists, but wasn't run).
  - **The Docker stack still has the old extraction rules.** Its stored jobs were enriched before the fixes. Rebuild (`docker compose up -d --build`) and re-crawl to update them; the crawl's upsert updates changed jobs.

## Step 12 — Sample outputs (`samples/`)

### 12.1 Samples come from the real running system, through the public API
- **Chose:** `scripts/export_samples.py` runs against `docker compose up`, the way a user works:
  1. Start a crawl of the static site and the dynamic site.
  2. Upload `samples/resumes/` (12 resumes + 3 broken files).
  3. Wait until the worker has parsed and matched everything.
  4. Save the CSV and JSON exports, and build `samples/match_table.md` from the match JSON.

  `--export-only` skips steps 1–3.
- **Why:** The samples prove the whole pipeline works (crawler → extractor → enrichment → parser + OCR → matcher → export), not just one function. Anyone can regenerate them with one command.
- **Alternatives:** *Writing the files from the offline functions* (like `make eval`) - no Docker needed, but it skips the crawler, worker, database and export code. *Copying files by hand from the UI* - not repeatable.

### 12.2 Exported as the recruiter, so contact details are masked
- **Chose:** The script logs in as the demo recruiter (from `.env`). Recruiters get masked email/phone in exports (decision 8.8); only an admin can ask for real ones.
- **Why:** The people are fake, but sample files are exactly what gets shared and committed. They should show the safe default, not real-looking contact data.

### 12.3 The brief's minimum fields: `description` and `summary` were missing from exports
- **Found:** The brief's Job record includes `description`, and its Candidate record includes `summary`. Both were stored and shown in the UI, but not in the CSV/JSON exports.
- **Fixed:** Added `description` to the job export columns and `summary` to the candidate columns (`routers/export.py`). The API tests now check both.
- **Trade-off:** `jobs.csv` gets bigger (multi-line text in quoted cells). CSV handles that, and the brief asks for the field.

### 12.4 DevBoard crawl depth: `max_depth` 6, not 3
- **Found:** The first run found only 45 of DevBoard's 66 jobs. DevBoard shows 15 jobs per page, and every "next page" link is one level deeper. Page 5's jobs are at depth 5, so `max_depth: 3` stopped early (49 pages = 4 listing pages + 45 jobs).
- **Chose:** `max_depth: 6` for the samples. Then all 66 jobs were found (71 pages).
- **Note for the demo and README:** when crawling a paginated site, `max_depth` must be at least the number of listing pages. That's how breadth-first depth works, not a bug, but it's easy to get wrong in the demo.

### 12.5 Bug in the script, not the API: polling at the same interval as the server's keep-alive
- **Found:** One run failed with `Server disconnected without sending a response` while waiting for tasks. The API was fine (no restart, no error in its log).
- **Cause:** Uvicorn closes an idle keep-alive connection after **5 seconds**, and the script also polled every **5 seconds**. So sometimes it reused a connection at the moment the server closed it. This is a well-known race.
- **Fixed:** The script polls every 2 seconds and retries a read once on a fresh connection. The UI polls every 1–2 seconds, so it isn't affected.
- **Alternative:** Raise uvicorn's `--timeout-keep-alive`. That only moves the race to another interval; the client should handle it.

### 12.6 Clean database for the samples
- **Chose:** `docker compose down -v` before the final run (this deletes only our own Docker test data), so the samples come from one run on an empty database. They don't contain test leftovers, like the "big file" test candidate from step 10.

### Verified (step 12)
- **Docker image rebuilt with the step 11 rules.** The final run started from an empty database:
  - **Crawls:** Fake Python Jobs gave 101 pages and 100 jobs. DevBoard gave 71 pages and 66 jobs, all rendered in Chromium. No page failed.
  - **Resumes:** 12 parsed, 2 of them with OCR. The 3 broken files were rejected with their reasons.
  - **Matching:** 1,992 pairs (12 × 166), and every task completed.
- **Checks on the files (script):**
  - All the brief's minimum Job and Candidate fields are present.
  - Every `posted_date` is ISO (YYYY-MM-DD); salaries are numbers (50 jobs have one); every `apply_url` is absolute; there's no HTML in descriptions.
  - Emails and phones are masked.
  - The match table has 12 × 10 = 120 rows.
- **The one "duplicate" (same title/company/location) is two different DevBoard postings** (ids 7 and 51: different dates and skills), so it's correctly kept.
- **Every candidate's top 3 is in their own role family, with no missing required skills.** The exception is Vasatika Matthews (junior analyst), who is missing Tableau. That's the input for the README hand check (step 13).
- **174 tests pass.**
- **Not verified:**
  - Running the script on another machine.
  - Fake Python Jobs needs internet, so the static crawl in the samples depends on that site being up. The tests themselves stay offline.

## Step 13 — README

### 13.1 One README that answers the brief's list, in the brief's order
- **Chose:** `README.md` has these sections:
  1. Setup (3 commands)
  2. Try it (the demo path)
  3. Done / not done, mapped line by line to the brief
  4. How matching works
  5. The 5-candidate hand check
  6. Evaluation
  7. Design decisions (the 11 main ones as a table, with links to this file)
  8. Privacy and security
  9. Known limitations
  10. Tests and tools
  11. Project layout
  12. Time spent
- **Why:** A reviewer checks the brief's list. The same order makes every item easy to find. The full reasoning stays in this file; the README only summarises it.
- **Alternative:** A short README with links to many docs - cleaner, but the brief asks for these things *in* the README.

### 13.2 Setup: `git clone`, `cp .env.example .env`, `docker compose up --build`
- **Chose:** Exactly 3 commands. `cp` also works in Windows PowerShell (it's an alias there), so one set of commands works on every OS.
- **Demo keys work out of the box:** `.env.example`'s placeholder keys still run, because the PII key falls back to a key derived from `SECRET_KEY` (decision 1.8). This was checked: with the exact placeholder values, encryption round-trips, and login and roles work.
- **New: a start-up warning** (`crypto.key_warnings()`, logged by the API). It fires when `PII_ENCRYPTION_KEY` isn't a real Fernet key, or when `SECRET_KEY` still says "change-me" or is shorter than 32 characters. Before this, the fallback was silent, so someone could run with demo keys without knowing. Tested both ways; with the real `.env` keys the Docker log shows no warning.
- **Alternatives:** *Refuse to start without real keys* - safest, but breaks the 3-command setup for reviewers. *Generate keys automatically on first start* - convenient, but then the keys live in the container, and losing it makes all stored contact details unreadable.

### 13.3 The hand check: 5 candidates, one per resume layout plus the hardest case
- **Chose:** Stacie Curtis (one column), Brian Harvey (two columns), Drew Morar (table), Anamika Terry (scanned) and Vasatika Matthews (scanned, 0 years). Each top 3 comes from `samples/match_table.md` and is judged by reading the resume and the job ad.
- **Result:** 4 clearly right. Vasatika's is the right kind of job but the wrong seniority (#1 asks for 4 years, #3 for 5).
- **Why she isn't fixed:** With 0 years, `min(1, 0 / minimum)` is 0 for *any* minimum, so a 2-year and a 5-year job look the same to the formula. That's written in the README as a limit and a possible next step, not tuned on five examples.

### 13.4 Bug found by the hand check: "spring" (the season) read as the Spring framework
- **Found:** Anamika Terry (Java, Spring Boot) had two non-tech Fake Python Jobs at ranks 7–8 with 73.8: "Chemist, analytical" and "Print production planner". Their filler text says "look call spring establish" and "run point spring room". "spring" was extracted as the skill **Spring**, and Spring Boot implies Spring, so she got the full required points.
- **Fixed:** `Spring` added to the case-sensitive words in `taxonomy.toml`, like Excel in step 11. A new test checks that the season doesn't match, "Java, Spring, Hibernate" does, and an explicit "spring" in a skills list still normalises.
- **Checked the rest:** The other skills found in Fake Python Jobs (Java, CSS, HTML, Agile, Django) really appear in those pages' text ("Flask HTML CSS web application Java"), so they're correct as far as the page says.
- **Regenerated:** The eval was unchanged by the fix. The Docker image was rebuilt and `samples/` regenerated from an empty database. No job requires Spring any more, and the only static-site jobs above 50 in anyone's top 10 are real Python jobs for Stacie (a Python developer).

### 13.5 Every claim in the README was checked
- **Corrected while checking:**
  - "Chromium ~20× slower" → **10–50×** (decision 5.4).
  - The reason for calling the Tesseract CLI directly: pytesseract needs Pillow and only wraps the same CLI. It's not about Application Control.
  - The export buttons are on the *Jobs* and *Candidates* pages (plus the match-table button), not on a single candidate's page.
  - The first build takes 10–15 minutes.
- **Time spent:** the user's own estimate, about 20–30 hours.

### Verified (step 13)
- **176 tests pass** (2 new: Spring, key warnings). `make eval` passes its gate.
- **Placeholder keys:** the app works with `.env.example`'s exact values (encryption round-trip, login, roles), and the API warns about them at start-up.
- **Docker:** rebuilt; `/health` ok; no key warning with the real `.env`.
- **The numbers in the hand check, eval and samples sections** were copied from the final `samples/` run and `eval/REPORT.md`.
- **Not verified:**
  - The setup **from a fresh `git clone`**: no repo yet, so this is step 15.
  - The README's links to `AI_USAGE.md`: that file comes in step 14.
  - The "Without Docker" and Linux venv commands (`.venv/bin/...`) weren't run; only the Windows equivalents were.

## Step 14 — AI_USAGE.md, CI and the demo script

### 14.1 AI_USAGE.md: say plainly that an AI assistant wrote most of the code
- **Chose:** A short file that says what each tool did, how the work was organised (one step at a time, a decision log, review after each step), what the user decided, and examples of AI mistakes that were caught.
- **Why:** The brief expects AI use and tests understanding in the follow-up call. Hiding or downplaying it is the real risk. Concrete examples (the "spring" bug, the extraction rules, the crawl depth) make the file believable and show that results were checked.
- **Alternatives:** A one-line "used Claude Code for help" (vague, and the call would show more), or a log of every prompt (too long, nobody reads it).
- **The ChatGPT row is left for the user to fill in:** the user said they also used ChatGPT, but only they know what for. Claude must not invent it.

### 14.2 CI: GitHub Actions with two jobs
- **Chose:** `.github/workflows/ci.yml`, run on every push and pull request.
  - `tests-and-eval`: Python 3.12, `apt install tesseract-ocr`, `pip install -r backend/requirements-dev.txt`, `pytest` from `backend/`, then `python scripts/eval.py` (which exits 1 if a metric falls below its minimum, so the eval is a regression gate in CI too).
  - `docker`: `cp .env.example .env`, `docker compose config --quiet`, `docker compose build api`.
- **Why:** Proves to a reviewer that the tests and the eval pass on a clean Linux machine, not only on mine. Tesseract is installed so the 2 OCR tests and the scanned resumes in the eval aren't skipped. No Playwright browser is installed: no test needs one (they use saved HTML).
- **Alternatives:** Tests only (faster, but doesn't catch a broken Dockerfile). A full `docker compose up` with a crawl in CI (closest to the demo, but slow, needs the internet, and flaky).
- **Trade-off:** The docker job takes ~10 minutes because of the big base image. It runs in parallel with the tests, so it doesn't slow them down.

### 14.3 Demo script: one scene per brief item, with pauses while crawls run
- **Chose:** a private demo script (kept locally, not in the repo): preparation (empty database, rehearse once), 7 scenes with times (~6 minutes in total), what to click and what to say, a checklist mapping every brief demo item to a scene, and what to do if something fails.
- **"One failure handled":** the 3 broken PDFs rejected at upload with clear reasons, while the 12 good files go through. It's already in the sample files, happens instantly, and is easy to explain.
- **Scanned resume:** the candidate scene opens Anamika Terry, a scanned resume, so it also proves OCR worked.
- **Alternatives for the failure:** a crawl outside the allowed domains (needs a typed URL, less visual) or cancelling a task (not really a failure).

### 14.4 README fix found while writing the script: max pages
- **Found:** The README's demo path gave max depth but not **max pages**. The crawl form defaults to 30 pages, so each crawl stops at fewer than 30 jobs (listing pages count as pages too): under half of DevBoard's 66 and under a third of the static site's 100.
- **Fixed:** The README and the demo script now say max pages 120 for both crawls (the values `export_samples.py` uses).

### Verified (step 14)
- The CI commands run on this machine with the same results: **176 tests pass**, the eval passes its gate, `docker compose config --quiet` succeeds, and the workflow file parses as YAML.
- **Drag and drop in the UI:** a file dropped on the upload box (simulated drop event in the browser) is picked up: the box highlights on drag-over, the file name and size are shown, and the upload button turns on.
- **Expired login:** with an expired token, an upload got 401 and the UI went back to the login page (correct). The user then logged in again in the browser pane.
- **Upload submission in the browser:** a dropped non-PDF file, submitted with *Upload resumes* → API 422, and the page shows "No valid PDF uploaded — not_a_resume.pdf: Not a PDF file (content does not start with %PDF)". Nothing was stored.
- **CSV download in the browser:** *Match table (top 10 per candidate, CSV)* → `GET /api/export/matches?format=csv&top=10` 200; the page creates a blob link named `matches-2026-12-05.csv` and clicks it. The file is `text/csv`, 45 KB, starts with the UTF-8 BOM (bytes EF BB BF), has the 12 expected columns and 120 rows (12 candidates × 10).
- The demo script's log texts were checked against the code (`[browser]` on crawl lines, `created (OCR)` on resume lines, `ocr_used` in the result).
- **Not verified:**
  - **The CI run on GitHub:** there's no repo yet (step 15).
  - Whether the browser pane actually **saves** the downloaded file to disk (the pane has no downloads view). The page side is verified (below); the user's rehearsal in a normal browser covers the save.
  - The demo timings: they're estimates until the user rehearses.
