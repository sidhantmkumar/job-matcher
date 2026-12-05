"""PDF -> text in human reading order, with OCR for scanned (image-only) pages.

Why not just page.get_text()? PDFs store text in *drawing* order, not reading order. In a
two-column resume that often alternates between the columns line by line ("CONTACT /
Senior Engineer / email / PROFILE ..."). So we work with positioned lines:

1. read every text line with its bounding box and font size (PyMuPDF "dict" mode)
2. look for a vertical gutter: an x position in the middle of the page that almost no line
   crosses, with plenty of lines on both sides -> two columns
3. emit lines top-to-bottom: full-width lines above the columns, then the left column,
   then the right column. A COLUMN_BREAK marker tells the parser a new column started.
4. lines on the same row (e.g. table cells) are joined with " | "

Pages with (almost) no text but with images are scanned: we render them and run Tesseract.
"""
import logging
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path

import fitz

from app.config import get_settings

log = logging.getLogger(__name__)

COLUMN_BREAK = "<<COLUMN BREAK>>"
_MIN_CHARS_PER_TEXT_PAGE = 40      # fewer real characters than this + images => scanned page
_ROW_TOLERANCE = 3.0               # points: lines whose baselines differ less are on one row
_CELL_GAP = 15.0                   # points: horizontal gap that separates table cells


class ResumeTextError(Exception):
    """The PDF opened but no usable text could be obtained. Message is user-facing."""


@dataclass
class Line:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    size: float
    page: int


@dataclass
class TextResult:
    text: str
    lines: list[Line] = field(default_factory=list)  # empty for OCR pages (no geometry/fonts)
    used_ocr: bool = False
    layout: str = "one_column"                        # one_column / two_column / scanned / mixed
    warnings: list[str] = field(default_factory=list)

    @property
    def name_hint(self) -> str | None:
        """Text of the biggest font on page 1's top third - almost always the person's name."""
        top = [l for l in self.lines if l.page == 0 and l.y0 < self._page1_height / 3 and len(l.text) <= 60]
        if not top:
            return None
        return max(top, key=lambda l: (l.size, -l.y0)).text

    _page1_height: float = 842.0


# --------------------------------------------------------------------------- text pages
def _page_lines(page: fitz.Page, page_no: int) -> list[Line]:
    lines = []
    for block in page.get_text("dict")["blocks"]:
        for line in block.get("lines", []):
            spans = [s for s in line["spans"] if s["text"].strip()]
            if not spans:
                continue
            text = " ".join("".join(s["text"] for s in spans).split())
            x0, y0, x1, y1 = line["bbox"]
            lines.append(Line(text, x0, y0, x1, y1, max(s["size"] for s in spans), page_no))
    return lines


def _find_gutter(lines: list[Line], width: float) -> float | None:
    """x of a column gutter, or None for a single-column page."""
    if len(lines) < 8:
        return None
    best_x, best_cross = None, None
    x = width * 0.2
    while x <= width * 0.8:
        crossing = sum(1 for l in lines if l.x0 < x < l.x1)
        if best_cross is None or crossing < best_cross:
            best_x, best_cross = x, crossing
        x += 2
    left = sum(1 for l in lines if l.x1 <= best_x)
    right = sum(1 for l in lines if l.x0 >= best_x)
    n = len(lines)
    if best_cross <= 0.15 * n and left >= 0.2 * n and right >= 0.2 * n:
        return best_x
    return None


def _rows(lines: list[Line]) -> list[str]:
    """Group lines into visual rows; cells in one row are joined with ' | '."""
    out: list[str] = []
    lines = sorted(lines, key=lambda l: (round(l.y0), l.x0))
    row: list[Line] = []
    for line in lines:
        if row and abs(line.y0 - row[0].y0) > _ROW_TOLERANCE:
            out.append(_join_row(row))
            row = []
        row.append(line)
    if row:
        out.append(_join_row(row))
    return out


def _join_row(row: list[Line]) -> str:
    row = sorted(row, key=lambda l: l.x0)
    parts = [row[0].text]
    for prev, cur in zip(row, row[1:]):
        parts.append(" | " if cur.x0 - prev.x1 > _CELL_GAP else " ")
        parts.append(cur.text)
    return "".join(parts)


def _order_page(lines: list[Line], width: float) -> tuple[list[str], bool]:
    gutter = _find_gutter(lines, width)
    if gutter is None:
        return _rows(lines), False
    left = [l for l in lines if l.x1 <= gutter]
    right = [l for l in lines if l.x0 >= gutter]
    full = [l for l in lines if l.x0 < gutter < l.x1]
    columns_top = min(l.y0 for l in left + right)
    above = [l for l in full if l.y0 < columns_top]
    below = [l for l in full if l.y0 >= columns_top]
    ordered = _rows(above) + _rows(left) + [COLUMN_BREAK] + _rows(right)
    if below:
        ordered += [COLUMN_BREAK] + _rows(below)
    return ordered, True


# --------------------------------------------------------------------------- OCR
_WINDOWS_TESSERACT_PATHS = (
    r"C:\Program Files\Tesseract-OCR\tesseract.exe",
    r"C:\Program Files (x86)\Tesseract-OCR\tesseract.exe",
)


def resolve_tesseract() -> str | None:
    """TESSERACT_CMD if it's on PATH (Docker/Linux), else the standard Windows install location
    (the Windows installer doesn't add itself to PATH)."""
    found = shutil.which(get_settings().tesseract_cmd)
    if found:
        return found
    return next((p for p in _WINDOWS_TESSERACT_PATHS if Path(p).is_file()), None)


def tesseract_available() -> bool:
    return resolve_tesseract() is not None


def ocr_page(page: fitz.Page) -> str:
    """Render the page to a grayscale PNG and run the Tesseract CLI on it (stdin -> stdout).

    Calling the binary directly avoids pytesseract/Pillow; --psm 3 = automatic page layout,
    which also handles columns.
    """
    settings = get_settings()
    png = page.get_pixmap(dpi=settings.ocr_dpi, colorspace=fitz.csGRAY).tobytes("png")
    cmd = resolve_tesseract()
    if cmd is None:
        raise ResumeTextError("OCR engine (Tesseract) is not installed")
    proc = subprocess.run(
        [cmd, "stdin", "stdout", "--psm", "3", "-l", "eng"],
        input=png, capture_output=True, timeout=settings.ocr_timeout_seconds, check=False,
    )
    if proc.returncode != 0:
        raise ResumeTextError(f"OCR failed: {proc.stderr.decode(errors='replace').strip()[:200]}")
    return proc.stdout.decode("utf-8", errors="replace")


def _is_scanned(page: fitz.Page, lines: list[Line]) -> bool:
    chars = sum(len(l.text.replace(" ", "")) for l in lines)
    return chars < _MIN_CHARS_PER_TEXT_PAGE and bool(page.get_images())


# --------------------------------------------------------------------------- entry point
def extract_text(path: str, ocr=None, ocr_available=None) -> TextResult:
    """`ocr` / `ocr_available` are injectable so tests don't need Tesseract installed.
    Defaults are looked up at call time (not bound at import), so they can be patched."""
    ocr = ocr or ocr_page
    ocr_available = ocr_available or tesseract_available
    fitz.TOOLS.mupdf_display_errors(False)
    try:
        doc = fitz.open(path)
    except Exception as exc:  # noqa: BLE001
        raise ResumeTextError(f"Cannot open PDF ({type(exc).__name__})") from exc

    result = TextResult(text="")
    out_lines: list[str] = []
    kinds: set[str] = set()
    try:
        if doc.page_count:
            result._page1_height = doc[0].rect.height
        for page_no, page in enumerate(doc):
            lines = _page_lines(page, page_no)
            if _is_scanned(page, lines):
                kinds.add("scanned")
                if not ocr_available():
                    result.warnings.append(f"Page {page_no + 1} is a scanned image and OCR is not available")
                    continue
                out_lines.extend(ocr(page).splitlines())
                result.used_ocr = True
            else:
                ordered, two_col = _order_page(lines, page.rect.width)
                kinds.add("two_column" if two_col else "one_column")
                out_lines.extend(ordered)
                result.lines.extend(lines)
            out_lines.append("")
    finally:
        doc.close()

    result.layout = next(iter(kinds)) if len(kinds) == 1 else ("mixed" if kinds else "one_column")
    result.text = "\n".join(out_lines).strip()
    if len(result.text.replace(COLUMN_BREAK, "").strip()) < 20:
        if "scanned" in kinds and not result.used_ocr:
            raise ResumeTextError(
                "Scanned (image-only) resume and OCR is not available on this server - flagged for manual review"
            )
        raise ResumeTextError("No readable text found in this PDF")
    return result
