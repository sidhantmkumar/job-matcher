"""Generate the mock job board's data: mock_site/public/data/jobs.json

    python scripts/generate_mock_jobs.py

Deterministic (fixed random seed), so the committed JSON is reproducible.
Data is deliberately "real-world messy" to exercise the pipeline:
  * skill tags use inconsistent spellings ("ReactJS", "k8s", "Postgres", "JS")
  * dates are a mix of ISO, "March 3, 2026" and "5 days ago"
  * salaries come as "$90k - $120k per year", "12-18 LPA", "EUR 55,000 - 70,000" or are missing
  * requirements and nice-to-haves are in separate sections, sometimes inline "... is a plus"
"""
import json
import random
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "mock_site" / "public" / "data" / "jobs.json"
TODAY = date(2026, 12, 1)
rng = random.Random(42)

# Messy spellings used in tags, so normalisation has something to do.
MESSY = {
    "React": ["ReactJS", "React.js", "react"], "JavaScript": ["JS", "Javascript", "ES6"],
    "Kubernetes": ["k8s", "Kubernetes"], "PostgreSQL": ["Postgres", "PostgreSQL", "psql"],
    "Node.js": ["NodeJS", "Node", "node.js"], "TypeScript": ["TS", "Typescript"],
    "Amazon S3": ["S3"], "Google Cloud": ["GCP"], "scikit-learn": ["sklearn"], "Go": ["Golang"],
    "CI/CD": ["CICD", "CI/CD"], "Machine Learning": ["ML", "machine learning"],
}

ARCHETYPES = [
    {
        "titles": ["Backend Developer (Python)", "Python Backend Engineer", "Senior Python Developer"],
        "required": ["Python", "Django", "PostgreSQL", "REST API", "Git"],
        "nice": ["Docker", "Celery", "Redis", "AWS"],
        "duties": ["design and build REST APIs used by our mobile and web apps",
                   "own services end to end, from design to on-call",
                   "improve query performance on large PostgreSQL tables"],
    },
    {
        "titles": ["Frontend Engineer (React)", "React Developer", "Senior Frontend Developer"],
        "required": ["JavaScript", "React", "TypeScript", "HTML", "CSS"],
        "nice": ["Next.js", "Redux", "Jest", "Figma"],
        "duties": ["build accessible, fast user interfaces", "work closely with designers in Figma",
                   "turn product ideas into polished features"],
    },
    {
        "titles": ["Full Stack Developer", "Full Stack Engineer (Node/React)"],
        "required": ["JavaScript", "Node.js", "React", "MongoDB"],
        "nice": ["TypeScript", "Docker", "AWS", "GraphQL"],
        "duties": ["ship features across the stack", "maintain our Node.js APIs and React frontend"],
    },
    {
        "titles": ["Data Engineer", "Senior Data Engineer", "Big Data Engineer"],
        "required": ["Python", "SQL", "Apache Spark", "Apache Airflow", "ETL"],
        "nice": ["Apache Kafka", "Snowflake", "dbt", "AWS"],
        "duties": ["build reliable batch and streaming pipelines", "model data for analytics teams"],
    },
    {
        "titles": ["DevOps Engineer", "Site Reliability Engineer", "Cloud Infrastructure Engineer"],
        "required": ["Linux", "Docker", "Kubernetes", "Terraform", "CI/CD"],
        "nice": ["AWS", "Prometheus", "Grafana", "Ansible", "Go"],
        "duties": ["run our Kubernetes platform", "automate infrastructure with Terraform",
                   "improve deployment pipelines and observability"],
    },
    {
        "titles": ["Machine Learning Engineer", "ML Engineer (NLP)", "Applied Scientist"],
        "required": ["Python", "Machine Learning", "PyTorch", "scikit-learn", "SQL"],
        "nice": ["Natural Language Processing", "Docker", "MLOps", "Hugging Face"],
        "duties": ["train and deploy models to production", "design experiments and evaluate models"],
    },
    {
        "titles": ["Data Analyst", "Business Intelligence Analyst", "Product Analyst"],
        "required": ["SQL", "Excel", "Data Analysis", "Tableau"],
        "nice": ["Python", "Power BI", "Statistics", "A/B Testing"],
        "duties": ["build dashboards for business teams", "answer product questions with data"],
    },
    {
        "titles": ["Java Backend Developer", "Senior Java Engineer"],
        "required": ["Java", "Spring Boot", "Microservices", "MySQL"],
        "nice": ["Apache Kafka", "Docker", "Kubernetes", "AWS"],
        "duties": ["build high-throughput payment services", "break a monolith into microservices"],
    },
    {
        "titles": ["Android Developer", "Mobile Engineer (Android)"],
        "required": ["Kotlin", "Android", "REST API"],
        "nice": ["Java", "Firebase", "CI/CD"],
        "duties": ["build features for an app with 2M users", "improve app performance and stability"],
    },
    {
        "titles": ["QA Automation Engineer", "SDET"],
        "required": ["Test Automation", "Selenium", "Python", "CI/CD"],
        "nice": ["Playwright", "Postman", "Load Testing", "Jenkins"],
        "duties": ["build our automated test suites", "work with developers to prevent regressions"],
    },
    {
        "titles": ["Go Backend Engineer", "Platform Engineer (Go)"],
        "required": ["Go", "Microservices", "PostgreSQL", "Docker"],
        "nice": ["Kubernetes", "gRPC", "Apache Kafka", "Google Cloud"],
        "duties": ["build low-latency services in Go", "design APIs used by other teams"],
    },
]

COMPANIES = ["Northwind Labs", "Bluepeak Analytics", "Cobalt Systems", "Lumen Health", "Orbital Pay",
             "GreenGrid Energy", "Kite Mobility", "Quillstack", "Saffron Retail", "Tidewater Logistics",
             "Helix Bio", "Nimbus Cloudworks", "Arcadia Games", "Mosaic Learning"]
CITIES = ["Bengaluru", "Pune", "Hyderabad", "Mumbai", "Delhi", "Chennai", "London", "Berlin",
          "New York", "Toronto"]
JOB_TYPES = ["Full-time"] * 6 + ["Contract", "Part-time", "Internship"]


def messy(skill: str) -> str:
    return rng.choice(MESSY[skill]) if skill in MESSY and rng.random() < 0.7 else skill


def salary_text(city: str, years: int) -> str | None:
    if rng.random() < 0.2:
        return None
    if city in ("Bengaluru", "Pune", "Hyderabad", "Mumbai", "Delhi", "Chennai"):
        low = 6 + years * 3 + rng.randint(0, 4)
        return f"{low}-{low + rng.randint(4, 10)} LPA"
    if city in ("London",):
        low = 45 + years * 8
        return f"£{low},000 - £{low + 20},000 per year"
    if city in ("Berlin",):
        low = 50 + years * 7
        return f"EUR {low},000 - {low + 15},000 a year"
    low = 80 + years * 12
    return f"${low}k - ${low + 30}k per year"


def posted_text() -> str:
    days = rng.randint(0, 40)
    style = rng.random()
    if style < 0.3:
        return "today" if days == 0 else f"{days} days ago"
    d = TODAY - timedelta(days=days)
    return d.isoformat() if style < 0.7 else d.strftime("%B %d, %Y")


def description(arch, required, nice, years, company) -> list[dict]:
    """Structured description blocks; the JS renders them as headings, paragraphs and lists."""
    intro = (f"{company} is hiring! You will {rng.choice(arch['duties'])} and "
             f"{rng.choice(arch['duties'])}.")
    blocks = [{"type": "p", "text": intro}, {"type": "h3", "text": "Requirements"}]
    req_items = [f"{years}+ years of professional experience" if years else "Open to graduates"]
    req_items += [f"Strong knowledge of {s}" if i % 2 == 0 else f"Hands-on experience with {s}"
                  for i, s in enumerate(required)]
    blocks.append({"type": "ul", "items": req_items})
    if nice:
        if rng.random() < 0.25:  # inline style instead of a section
            blocks.append({"type": "p", "text": f"Experience with {nice[0]} is a plus."})
            nice = nice[1:]
        if nice:
            blocks.append({"type": "h3", "text": rng.choice(["Nice to have", "Bonus points", "Preferred"])})
            blocks.append({"type": "ul", "items": [f"Familiarity with {s}" for s in nice]})
    blocks.append({"type": "h3", "text": "Benefits"})
    blocks.append({"type": "ul", "items": ["Health insurance", "Learning budget for courses (e.g. Excel, AWS)",
                                           "Flexible hours"]})
    return blocks


def make_job(i: int) -> dict:
    arch = ARCHETYPES[i % len(ARCHETYPES)]
    years = rng.choice([0, 1, 2, 2, 3, 3, 4, 5, 6])
    title = rng.choice(arch["titles"])
    if years >= 5 and not title.startswith("Senior"):
        title = "Senior " + title
    required = rng.sample(arch["required"], k=min(len(arch["required"]), rng.randint(3, 5)))
    nice = rng.sample(arch["nice"], k=rng.randint(1, len(arch["nice"])))
    company = rng.choice(COMPANIES)
    remote = rng.random() < 0.2
    city = rng.choice(CITIES)
    job_type = "Internship" if years == 0 and rng.random() < 0.5 else rng.choice(JOB_TYPES)
    return {
        "id": i + 1,
        "title": title,
        "company": company,
        "location": "Remote" if remote else city,
        "job_type": job_type,
        "salary": salary_text(city, years),
        "posted": posted_text(),
        # Tags: most jobs list required skills as tags (messy spellings); some don't, so the
        # extractor must rely on the description alone.
        "tags": [messy(s) for s in required] if rng.random() < 0.75 else [],
        "description": description(arch, required, nice, years, company),
    }


def main() -> None:
    jobs = [make_job(i) for i in range(66)]
    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(json.dumps(jobs, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(jobs)} jobs to {OUT}")


if __name__ == "__main__":
    main()
