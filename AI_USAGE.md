# AI usage

The brief asks which AI tools I used and for what. Short answer: **an AI coding assistant wrote most of
the code and documentation, step by step, under my direction.** I decided what to build and in which
order, reviewed every step, ran and checked the results, and asked for fixes when something looked wrong.

## Tools

| Tool | Used for |
|---|---|
| **Claude Code** (Anthropic, in the Claude desktop app) | The main tool. It wrote most of the code (backend, crawler, extractors, resume parser, matching, API, UI, Docker setup), the tests, the evaluation, the sample-export script and most of the documentation. It also ran commands for me: tests, the Docker stack, crawls, the evaluation, browser checks of the UI. |
| **ChatGPT** (OpenAI) | Helped in making decisions as to what technologies to use and what which ones would be easier to implement according to our system limits. |

No AI runs **inside** the product. Matching, skill extraction and resume parsing are rules and formulas
(taxonomy + regular expressions + a weighted score), so every result can be explained and tested offline.

## How the work was done

1. **The plan.** I read the brief and we split it into 15 steps (the decisions of each are in `docs/DECISIONS.md`).
   I asked for **one step at a time**: nothing started before I had reviewed the previous step and said go.
2. **A decision log after every step.** For each step the assistant had to explain, in a table and in
   `docs/DECISIONS.md`, what was chosen, why, the alternatives and the trade-offs, plus an honest
   "verified / not verified" list. I asked for this so that I can explain every part of the code,
   which the brief requires for the follow-up call.
3. **My review.** After each step I read the decisions, asked questions where something wasn't clear,
   and decided whether to accept it, change it, or go on.
4. **Checking.** Tests (176, offline), the offline evaluation (`scripts/eval.py`), the full Docker stack
   and the sample outputs were run for real; the numbers in the README come from those runs, not from estimates.

## What I decided (not the AI)

- **The extra features**: privacy guardrails (encrypted email/phone, masked logs and exports, audit log,
  delete and retention), login with three roles, resume versions with score changes, and an offline evaluation.
- **Rejecting RAGAS** for the evaluation: it measures LLM answers against retrieved text, and this system
  has no LLM generation. Precision/recall and ranking metrics (Precision@3, NDCG) fit what the system does.
- **Working method**: one step at a time, a written decision log, and honesty about what is not verified.
- **Fixes I asked for after looking at results**: the data-analyst candidates' matches looked wrong
  (BI tools like Tableau/Power BI didn't count as data analysis), so I asked for that to be fixed (step 7.13).
  I also asked for the plan to be re-checked against the brief, which found that no step covered the
  GitHub repo itself, so step 15 was added.
- **Installing Docker and Git** on my machine so the whole stack could be tested for real (step 10).
- **The time estimate** in the README (about 20–30 hours) is mine.

## Things the AI got wrong that we caught

These are recorded in `docs/DECISIONS.md`. A few examples:
- Several job-text extraction rules (e.g. "excel at" read as the skill Excel, "no Java needed" read as
  requiring Java). Caught by the hand-labelled evaluation in step 11 and fixed.
- "spring" (the season, in filler text) read as the Spring framework, so a Java developer got a chemist
  job high in their list. Caught by the README hand check in step 13 and fixed.
- A crawl depth that was too small for the paginated demo site (45 of 66 jobs), found while making the samples.
- Three wrong claims in a README draft (numbers and reasons), found when they were checked against the code.

## What this means for the follow-up call

I can't claim I typed the code. What I can do, and prepared for, is explain **why** each part is built
the way it is and how it works: the decision log is written for that. If I'm asked about a detail I'm not
sure of, I'll say so and reason it out rather than guess.
