# Sample outputs

Real outputs of the running system: `docker compose up`, then `python scripts/export_samples.py`.
That script uses the public API, just like a user. It crawls both job sites, uploads the resumes in
`resumes/`, waits for the worker to parse and match everything, then saves the exports below.
Generated on 2026-12-05 from an empty database.

| File | What it is |
|---|---|
| `jobs.csv` / `jobs.json` | **166 jobs**: 100 from Fake Python Jobs (static site, plain HTTP) and 66 from DevBoard (our JavaScript site, rendered in headless Chromium) |
| `candidates.csv` / `candidates.json` | **12 parsed candidates** from `resumes/`. Anamika Terry and Vasatika Matthews were scanned PDFs, read with OCR (`parsed_with_ocr: true`) |
| `matches_top10.csv` / `matches_top10.json` | **The match table**: each candidate's 10 best jobs, with score, matched / missing skills and the explanation (120 rows) |
| `match_table.md` | The same top-10 table, easy to read on GitHub |
| `resumes/` | The input resumes (4 layouts, 2 scanned) + 3 broken files + `ground_truth.json`. See `DATA_SOURCES.md` |

## Things to know when reading them
- **Emails and phone numbers are masked** (`a***@example.com`, `***05`). The export was made as the recruiter, and only an admin can export real contact details. All people are fake (Faker).
- **The 3 broken files are not in `candidates`.** They were rejected at upload with a clear reason ("Corrupt PDF ...", "PDF is password-protected ...", "Not a PDF file ..."). That's the brief's "fail with a clear message".
- **87 of the 100 Fake Python Jobs have no skills.** Most are non-tech jobs (Surgeon, Ecologist...), and their descriptions are filler text. They correctly score low for every candidate.
- **IDs are random.** A new run gives new `job_id` / `candidate_id` values. Equal scores can then swap places.
- **CSV files start with a BOM,** so Excel opens them as UTF-8. Lists are joined with `; `. Text starting with `=`, `+`, `-` or `@` gets a `'` in front (protects against CSV formula injection).
- **Relative dates are dated from the crawl day.** DevBoard writes some dates as "36 days ago", and these become a real date counted back from the day of the crawl.
- **Two DevBoard jobs share title, company and location** ("Business Intelligence Analyst" at Mosaic Learning, Remote). They're different postings, with different dates and skills, so they're kept as two jobs.
