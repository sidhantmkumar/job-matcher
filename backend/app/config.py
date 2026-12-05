"""Application settings, read from environment variables / .env."""
from functools import lru_cache
from pathlib import Path

from pydantic_settings import BaseSettings, SettingsConfigDict

BACKEND_DIR = Path(__file__).resolve().parent.parent
LOCAL_DATA_DIR = BACKEND_DIR / "data"


class Settings(BaseSettings):
    # .env in the current dir, or the repo root when running from backend/ in local dev.
    model_config = SettingsConfigDict(env_file=(".env", "../.env"), extra="ignore")

    # Empty -> local SQLite file, so the project runs without Docker for development/tests.
    database_url: str = ""

    pii_encryption_key: str = ""
    secret_key: str = "dev-only-secret-change-me"
    access_token_minutes: int = 480

    seed_admin_email: str = "admin@example.com"
    seed_admin_password: str = "admin123"
    seed_recruiter_email: str = "recruiter@example.com"
    seed_recruiter_password: str = "recruiter123"

    upload_dir: str = str(LOCAL_DATA_DIR / "uploads")
    max_upload_mb: int = 20
    max_pdf_pages: int = 10
    raw_pdf_retention_days: int = 90
    max_files_per_upload: int = 50
    tesseract_cmd: str = "tesseract"  # OCR engine binary; installed in the Docker image
    ocr_dpi: int = 300
    ocr_timeout_seconds: int = 90

    crawler_user_agent: str = "JobMatcherBot/1.0 (+educational project)"
    crawler_default_delay_seconds: float = 1.0
    crawler_max_retries: int = 3
    crawler_timeout_seconds: float = 15.0
    # Global allow-list: crawls may only touch these domains (and their subdomains).
    # Stops the crawler being pointed at internal services (SSRF). "*" disables the check.
    crawler_allowed_domains: str = "realpython.github.io,mock-site,localhost,127.0.0.1"
    crawler_max_page_bytes: int = 5 * 1024 * 1024
    crawler_max_retry_wait_seconds: float = 60.0

    @property
    def allowed_domain_list(self) -> list[str]:
        return [d.strip().lower() for d in self.crawler_allowed_domains.split(",") if d.strip()]

    @property
    def resolved_database_url(self) -> str:
        if self.database_url:
            return self.database_url
        LOCAL_DATA_DIR.mkdir(parents=True, exist_ok=True)
        return f"sqlite:///{LOCAL_DATA_DIR / 'matcher.db'}"


@lru_cache
def get_settings() -> Settings:
    return Settings()
