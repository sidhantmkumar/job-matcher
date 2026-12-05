"""Generate fake resume PDFs in varied layouts + broken files, with a ground-truth file.

    python scripts/generate_resumes.py            -> samples/resumes/*.pdf + ground_truth.json

Layouts (the brief asks for variety):
  one_column  classic single column
  two_column  sidebar (contact, skills, education) + main column. Text is drawn row by row,
              alternating columns, so a naive "read in drawing order" extractor mixes them up.
  table       skills in a table (category | skills)
  scanned     a one-column resume rasterised to an image: NO text layer -> needs OCR
Broken files (for failure handling): encrypted.pdf, corrupt.pdf, not_a_pdf.pdf

People are fake (Faker, fixed seed); emails use example.com/.org/.net domains, which are
reserved and can never belong to a real person.
"""
import json
import random
from datetime import date
from pathlib import Path

import fitz  # PyMuPDF: used to rasterise the "scanned" resume and to encrypt a PDF
from faker import Faker
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.utils import simpleSplit
from reportlab.pdfgen import canvas
from reportlab.platypus import Table, TableStyle

OUT = Path(__file__).resolve().parent.parent / "samples" / "resumes"
TODAY = date(2026, 12, 1)
fake = Faker(["en_IN", "en_US", "en_GB"])
Faker.seed(7)
rng = random.Random(7)

W, H = A4
MARGIN = 50

ARCHETYPES = [
    ("Backend Developer", ["Python", "Django", "PostgreSQL", "REST APIs", "Docker", "Git", "Redis", "Celery"],
     "Backend developer who designs and scales Python services and APIs."),
    ("Frontend Engineer", ["JavaScript", "ReactJS", "TypeScript", "HTML5", "CSS3", "Redux", "Jest", "Figma"],
     "Frontend engineer focused on fast, accessible React interfaces."),
    ("Data Engineer", ["Python", "SQL", "PySpark", "Airflow", "Kafka", "AWS", "Snowflake", "ETL"],
     "Data engineer building reliable batch and streaming pipelines."),
    ("DevOps Engineer", ["Linux", "Docker", "k8s", "Terraform", "AWS", "Jenkins", "Prometheus", "Ansible"],
     "DevOps engineer automating infrastructure and CI/CD pipelines."),
    ("Machine Learning Engineer", ["Python", "PyTorch", "sklearn", "Pandas", "NLP", "SQL", "Docker", "MLflow"],
     "ML engineer taking models from notebooks to production."),
    ("Data Analyst", ["SQL", "Excel", "Tableau", "Power BI", "Python", "Statistics"],
     "Data analyst turning messy data into clear business decisions."),
    ("Java Developer", ["Java", "Spring Boot", "Microservices", "MySQL", "Kafka", "Docker", "JUnit"],
     "Java developer building high-throughput backend services."),
    ("Android Developer", ["Kotlin", "Android", "Java", "Firebase", "REST APIs", "Git"],
     "Android developer shipping apps used by millions."),
    ("QA Automation Engineer", ["Selenium", "Python", "Test Automation", "Jenkins", "Postman", "Playwright"],
     "QA engineer who builds automated test suites that catch bugs early."),
    ("Go Developer", ["Golang", "Docker", "Kubernetes", "PostgreSQL", "gRPC", "Microservices"],
     "Go developer writing low-latency distributed services."),
    ("Full Stack Developer", ["Node.js", "ReactJS", "MongoDB", "TypeScript", "Express", "AWS"],
     "Full stack developer comfortable from database to browser."),
    ("Junior Data Analyst", ["Excel", "SQL", "Python", "Power BI"],
     "Recent graduate eager to start a career in analytics."),
]
CITIES = ["Bengaluru", "Pune", "Hyderabad", "Mumbai", "Delhi", "Chennai", "London", "Berlin", "Toronto"]
DEGREES = [("B.Tech in Computer Science", "Indian Institute of Technology Delhi"),
           ("B.E. in Information Technology", "Pune University"),
           ("M.Sc in Data Science", "University of Edinburgh"),
           ("B.Sc in Mathematics", "Delhi University"),
           ("MCA", "Anna University"),
           ("M.Tech in Software Engineering", "BITS Pilani")]
LAYOUTS = ["one_column", "two_column", "table", "two_column", "one_column", "table",
           "scanned", "two_column", "one_column", "table", "two_column", "scanned"]
DATE_STYLES = ["mon", "num", "year"]


def fmt(d: date | None, style: str) -> str:
    if d is None:
        return "Present"
    return {"mon": d.strftime("%b %Y"), "num": d.strftime("%m/%Y"), "year": str(d.year)}[style]


def make_person(i: int) -> dict:
    title, skills, pitch = ARCHETYPES[i % len(ARCHETYPES)]
    years = 0 if title.startswith("Junior") else rng.choice([1, 2, 3, 4, 5, 6, 8])
    first, last = fake.first_name(), fake.last_name()
    style = DATE_STYLES[i % 3]
    # Work history: consecutive jobs that add up to `years`, newest first.
    jobs, end, remaining = [], None, years
    while remaining > 0:
        span = min(remaining, rng.choice([1, 2, 3]))
        end_d = end or TODAY
        start_year = end_d.year - span
        start_month = rng.randint(1, 12) if style != "year" else 1
        start = date(start_year, start_month, 1)
        role = ("Senior " if remaining == years and years >= 5 else "") + title if not jobs else title
        jobs.append({"title": role, "company": fake.company(), "start": start, "end": end,
                     "bullets": [f"Built {rng.choice(['internal tools', 'customer features', 'data pipelines', 'APIs'])} "
                                 f"using {rng.choice(skills)} and {rng.choice(skills)}",
                                 f"Improved {rng.choice(['performance', 'reliability', 'test coverage'])} by "
                                 f"{rng.randint(15, 60)}%"]})
        end, remaining = start, remaining - span
    degree, uni = rng.choice(DEGREES)
    grad_year = (jobs[-1]["start"].year if jobs else TODAY.year) - rng.choice([0, 1])
    city = rng.choice(CITIES)
    person = {
        "file": f"{i + 1:02d}_{first.lower()}_{last.lower()}_{LAYOUTS[i]}.pdf".replace(" ", ""),
        "layout": LAYOUTS[i],
        "name": f"{first} {last}",
        "email": f"{first.lower()}.{last.lower()}@{rng.choice(['example.com', 'example.org', 'example.net'])}".replace(" ", ""),
        "phone": rng.choice(["+91 9", "+91-8", "+44 7700 9", "+1 (416) 55"]) + "".join(str(rng.randint(0, 9)) for _ in range(8)),
        "city": city,
        "current_title": jobs[0]["title"] if jobs else title,
        "summary": f"{pitch} {f'{years}+ years of experience' if years else 'Strong academic projects'} "
                   f"working with {', '.join(skills[:3])}.",
        "skills": skills,
        "jobs": jobs,
        "date_style": style,
        "education": [{"degree": degree, "institution": uni, "year": grad_year}],
        "years_experience": years,
    }
    return person


# --------------------------------------------------------------------------- drawing helpers
class Writer:
    """Tiny top-to-bottom text writer on a ReportLab canvas, inside a column."""

    def __init__(self, c, x, width, y=H - MARGIN):
        self.c, self.x, self.width, self.y = c, x, width, y

    def line(self, text, size=10, bold=False, gap=4, color=colors.black):
        font = "Helvetica-Bold" if bold else "Helvetica"
        self.c.setFillColor(color)
        for part in simpleSplit(text, font, size, self.width):
            self.c.setFont(font, size)
            self.c.drawString(self.x, self.y, part)
            self.y -= size + gap
        self.c.setFillColor(colors.black)

    def heading(self, text):
        self.y -= 6
        self.line(text.upper(), size=11, bold=True, gap=2, color=colors.HexColor("#1f3a5f"))
        self.c.setStrokeColor(colors.HexColor("#1f3a5f"))
        self.c.line(self.x, self.y + 8, self.x + self.width, self.y + 8)
        self.y -= 6

    def space(self, n=6):
        self.y -= n


def experience_lines(p):
    for job in p["jobs"]:
        yield ("bold", f"{job['title']} - {job['company']}")
        yield ("plain", f"{fmt(job['start'], p['date_style'])} - {fmt(job['end'], p['date_style'])}")
        for b in job["bullets"]:
            yield ("plain", f"• {b}")
    if not p["jobs"]:
        yield ("plain", "Internship and academic projects in data analysis.")


def edu_lines(p):
    for e in p["education"]:
        yield f"{e['degree']}"
        yield f"{e['institution']}, {e['year']}"


def draw_one_column(c, p, skills_as_table=False):
    w = Writer(c, MARGIN, W - 2 * MARGIN)
    w.line(p["name"], size=22, bold=True, gap=6)
    w.line(p["current_title"], size=13, gap=6)
    w.line(f"{p['email']} | {p['phone']} | {p['city']}", size=10)
    w.heading("Summary")
    w.line(p["summary"])
    w.heading("Skills")
    if skills_as_table:
        half = (len(p["skills"]) + 1) // 2
        data = [["Category", "Skills"],
                ["Core", ", ".join(p["skills"][:half])],
                ["Tools", ", ".join(p["skills"][half:])]]
        t = Table(data, colWidths=[90, W - 2 * MARGIN - 90])
        t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.5, colors.grey),
                               ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8eef8")),
                               ("FONT", (0, 0), (-1, 0), "Helvetica-Bold")]))
        _, th = t.wrapOn(c, W, H)
        t.drawOn(c, MARGIN, w.y - th + 10)
        w.y -= th + 4
    else:
        w.line(", ".join(p["skills"]))
    w.heading("Experience")
    for kind, text in experience_lines(p):
        w.line(text, bold=kind == "bold")
    w.heading("Education")
    for text in edu_lines(p):
        w.line(text)


def draw_two_column(c, p):
    """Sidebar left (contact, skills, education), main right (name, profile, experience).

    Blocks are emitted alternating left/right so the PDF's internal text order is interleaved.
    """
    side_w, gap = 150, 25
    left = Writer(c, MARGIN, side_w)
    right = Writer(c, MARGIN + side_w + gap, W - 2 * MARGIN - side_w - gap)
    c.setFillColor(colors.HexColor("#f0f3f8"))
    c.rect(MARGIN - 10, MARGIN, side_w + 20, H - 2 * MARGIN + 20, fill=1, stroke=0)
    c.setFillColor(colors.black)

    left_blocks = [lambda: left.heading("Contact"), lambda: left.line(p["email"], size=8),
                   lambda: left.line(p["phone"], size=9), lambda: left.line(p["city"], size=9),
                   lambda: left.heading("Skills")]
    left_blocks += [lambda s=s: left.line(s, size=9, gap=3) for s in p["skills"]]
    left_blocks += [lambda: left.heading("Education")] + [lambda t=t: left.line(t, size=9) for t in edu_lines(p)]

    right_blocks = [lambda: right.line(p["name"], size=20, bold=True, gap=6),
                    lambda: right.line(p["current_title"], size=12, gap=6),
                    lambda: right.heading("Profile"), lambda: right.line(p["summary"]),
                    lambda: right.heading("Experience")]
    right_blocks += [lambda k=k, t=t: right.line(t, bold=k == "bold") for k, t in experience_lines(p)]

    for i in range(max(len(left_blocks), len(right_blocks))):  # interleave drawing order
        if i < len(right_blocks):
            right_blocks[i]()
        if i < len(left_blocks):
            left_blocks[i]()


def render_pdf(path: Path, p: dict) -> None:
    c = canvas.Canvas(str(path), pagesize=A4)
    c.setTitle(f"Resume - {p['name']}")
    if p["layout"] == "two_column":
        draw_two_column(c, p)
    else:
        draw_one_column(c, p, skills_as_table=p["layout"] == "table")
    c.showPage()
    c.save()


def rasterise(path: Path) -> None:
    """Replace a text PDF with an image-only copy (what a phone scan of a printout looks like)."""
    src = fitz.open(path)
    out = fitz.open()
    for page in src:
        pix = page.get_pixmap(dpi=150, colorspace=fitz.csGRAY)
        new = out.new_page(width=page.rect.width, height=page.rect.height)
        new.insert_image(new.rect, pixmap=pix)
    src.close()
    data = out.tobytes(garbage=3, deflate=True)
    out.close()
    path.write_bytes(data)


def broken_files(people) -> None:
    sample = OUT / people[0]["file"]
    doc = fitz.open(sample)
    doc.save(OUT / "bad_encrypted.pdf", encryption=fitz.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="owner")
    doc.close()
    (OUT / "bad_corrupt.pdf").write_bytes(sample.read_bytes()[:1500])  # truncated mid-file
    (OUT / "bad_not_a_pdf.pdf").write_text("This is a Word document saved with the wrong extension.\n")


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)
    people = [make_person(i) for i in range(len(LAYOUTS))]
    for p in people:
        path = OUT / p["file"]
        render_pdf(path, p)
        if p["layout"] == "scanned":
            rasterise(path)
    broken_files(people)
    truth = [{k: p[k] for k in ("file", "layout", "name", "email", "phone", "city", "current_title",
                                "skills", "years_experience", "education")} for p in people]
    (OUT / "ground_truth.json").write_text(json.dumps(truth, indent=1, default=str), encoding="utf-8")
    print(f"Wrote {len(people)} resumes + 3 broken files to {OUT}")


if __name__ == "__main__":
    main()
