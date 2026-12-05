# Evaluation (`make eval`)

Run from the repo root: `python scripts/eval.py` (or `make eval`). It's offline: no database, no
Docker, no internet. It calls the same functions the API and the worker use, then writes:

- `eval/REPORT.md`: tables and every single difference, for people to read.
- `eval/results.json`: the numbers, for scripts and CI.

The exit code is 1 if a number drops below its minimum (`MINIMUMS` in `scripts/eval.py`), so CI can
catch a change that makes things worse.

## What is measured, and against what

| Part | Data | Correct answers ("ground truth") |
|---|---|---|
| Resume parsing | the 12 sample PDFs in `samples/resumes/` (4 layouts, 2 scanned) + 3 broken files | `samples/resumes/ground_truth.json`, written by the generator that made the PDFs |
| Skill extraction (hard) | 20 hand-written job ads in `eval/job_descriptions.json`, each with a trap | hand labels in the same file |
| Skill extraction (easy) | the 66 DevBoard ads (`mock_site/public/data/jobs.json`) | rebuilt from the generator's fixed sentences ("Strong knowledge of X") |
| Ranking | 12 candidates × 66 DevBoard jobs, scored by the real `score_match()` | hand labels by role family in `eval/relevance.json` |

## The numbers, in plain words

- **Precision:** of the things we found, how many were right. Low = we add wrong skills.
- **Recall:** of the things that were there, how many we found. Low = we miss skills.
- **F1:** one number that is only high when both are high.
- **Grade:** how good a job is for a candidate. 2 = the kind of job they want; 1 = a related job they could do; 0 = not a fit. A "Senior" job is one grade lower for someone with under 3 years.
- **Precision@3:** of a candidate's top 3 jobs, how many are grade 2. This is what a user sees first.
- **NDCG@10:** how good the order of the top 10 is, from 0 to 1. 1 = the best jobs are exactly at the top. A good job ranked low counts less than one ranked high.
- **Baselines:** the same ranking measured for a *random* order (the floor) and for *skill overlap only* (Jaccard). A scorer is only useful if it beats them.

## Honest limits

- **The resumes and DevBoard ads are generated, so they're a best case.** Their wording is cleaner than real documents. The 20 hand-written ads are the more realistic test.
- **The hand labels were written by the developer (with an AI assistant), not by independent recruiters.** They were written before the extractor was run on the ads. But after the first run, some extraction rules were fixed (see `docs/DECISIONS.md`, step 11). So the hand-ad numbers after the fixes are on data the system has "seen". Both the before and after numbers are recorded there.
- **Relevance is labelled by role family, not pair by pair.** That's 12 + 36 decisions instead of 792. It ignores city, and uses only one seniority rule.
- **On DevBoard data, skill overlap alone is almost as good as the full scorer.** The jobs are clean role templates, so skills separate them easily. The scorer's extra parts (required vs nice-to-have, experience, location, explanations) barely show in these numbers.
- **Without Tesseract installed, the 2 scanned resumes are skipped** (the report says so). The numbers then cover 10 resumes.
