"""Upload checks: everything that can be decided before parsing, with a clear message per failure.

Order matters: cheap checks first (size, magic bytes), then actually opening the PDF.
"""
import hashlib
import re
import uuid
from dataclasses import dataclass
from pathlib import Path

import fitz  # PyMuPDF

from app.config import get_settings


_CONTENT_DAMAGE_MARKERS = ("premature end", "syntax error in content stream", "page may not be correct",
                           "cannot find object", "unexpected eof")


class UploadRejected(Exception):
    """The file can never be parsed. The message is shown to the user as-is."""


@dataclass
class AcceptedFile:
    original_filename: str
    stored_path: str
    sha256: str
    pages: int
    size_bytes: int


def safe_display_name(filename: str | None) -> str:
    """Keep only the base name and harmless characters. Never used as a path."""
    name = Path((filename or "resume.pdf").replace("\\", "/")).name
    name = re.sub(r"[^\w.\- ()]", "_", name).strip() or "resume.pdf"
    return name[:200]


def validate_pdf_bytes(data: bytes) -> int:
    """Raises UploadRejected with a user-facing reason; returns the page count if the PDF is usable."""
    settings = get_settings()
    max_bytes = settings.max_upload_mb * 1024 * 1024
    if len(data) == 0:
        raise UploadRejected("File is empty")
    if len(data) > max_bytes:
        raise UploadRejected(f"File is larger than {settings.max_upload_mb} MB")
    # Real PDFs start with "%PDF-" (allowing a little junk before it, as some generators do).
    # The file name and the browser's Content-Type are NOT trusted.
    if b"%PDF-" not in data[:1024]:
        raise UploadRejected("Not a PDF file (content does not start with %PDF)")
    fitz.TOOLS.mupdf_display_errors(False)  # collect MuPDF warnings instead of printing them
    fitz.TOOLS.reset_mupdf_warnings()
    try:
        doc = fitz.open(stream=data, filetype="pdf")
    except Exception as exc:  # noqa: BLE001 - PyMuPDF raises several types for broken files
        raise UploadRejected(f"Corrupt PDF: cannot be opened ({type(exc).__name__})") from exc
    try:
        if doc.needs_pass or doc.is_encrypted:
            raise UploadRejected("PDF is password-protected (encrypted). Please upload an unlocked copy")
        if doc.page_count == 0:
            raise UploadRejected("Corrupt PDF: no pages could be read")
        if doc.page_count > settings.max_pdf_pages:
            raise UploadRejected(f"PDF has {doc.page_count} pages; resumes are limited to {settings.max_pdf_pages}")
        try:
            for page in doc:  # forces every page to load; truncated files fail here
                page.get_text("text")
        except Exception as exc:  # noqa: BLE001
            raise UploadRejected(f"Corrupt PDF: page content is damaged ({type(exc).__name__})") from exc
        # MuPDF silently repairs broken files. A repaired cross-reference table is harmless, but
        # damaged page content means we'd parse a fragment (e.g. a truncated upload) - reject it.
        warnings = fitz.TOOLS.mupdf_warnings().lower()
        if doc.is_repaired and any(m in warnings for m in _CONTENT_DAMAGE_MARKERS):
            raise UploadRejected("Corrupt PDF: the file is truncated or damaged, so its content would be incomplete")
        if doc.is_repaired and not any(page.get_text("text").strip() or page.get_images() for page in doc):
            raise UploadRejected("Corrupt PDF: the file is damaged and contains no readable content")
        return doc.page_count
    finally:
        doc.close()


def store_upload(data: bytes, original_filename: str | None) -> AcceptedFile:
    """Validate, then save under a random name (the user's file name never touches the filesystem)."""
    pages = validate_pdf_bytes(data)
    upload_dir = Path(get_settings().upload_dir)
    upload_dir.mkdir(parents=True, exist_ok=True)
    path = upload_dir / f"{uuid.uuid4().hex}.pdf"
    path.write_bytes(data)
    return AcceptedFile(
        original_filename=safe_display_name(original_filename),
        stored_path=str(path),
        sha256=hashlib.sha256(data).hexdigest(),
        pages=pages,
        size_bytes=len(data),
    )
