"""PII protection helpers: field encryption, lookup hashes and masking."""
import base64
import hashlib
import hmac
import re

from cryptography.fernet import Fernet, InvalidToken
from sqlalchemy import String
from sqlalchemy.types import TypeDecorator

from app.config import get_settings


def _fernet() -> Fernet:
    key = get_settings().pii_encryption_key
    try:
        return Fernet(key.encode())
    except (ValueError, TypeError):
        # No valid key configured (local dev / tests): derive one from SECRET_KEY so data is
        # still encrypted. Production must set PII_ENCRYPTION_KEY explicitly.
        digest = hashlib.sha256(get_settings().secret_key.encode()).digest()
        return Fernet(base64.urlsafe_b64encode(digest))


def key_warnings() -> list[str]:
    """Warnings for start-up: the app still works with demo keys, but nobody should run it unknowingly."""
    settings = get_settings()
    warnings = []
    try:
        Fernet(settings.pii_encryption_key.encode())
    except (ValueError, TypeError):
        warnings.append("PII_ENCRYPTION_KEY is not a valid Fernet key: using a key derived from SECRET_KEY. "
                        "Set a real key (command in .env.example) before storing real resumes.")
    if "change-me" in settings.secret_key or len(settings.secret_key) < 32:
        warnings.append("SECRET_KEY is a placeholder or too short: login tokens could be forged. Set a long random value.")
    return warnings


def encrypt(value: str | None) -> str | None:
    if value is None:
        return None
    return _fernet().encrypt(value.encode()).decode()


def decrypt(token: str | None) -> str | None:
    if token is None:
        return None
    try:
        return _fernet().decrypt(token.encode()).decode()
    except InvalidToken:
        return None


def lookup_hash(value: str | None) -> str | None:
    """Deterministic keyed hash, so we can find a candidate by email without storing it in clear."""
    if not value:
        return None
    normalised = value.strip().lower()
    return hmac.new(get_settings().secret_key.encode(), normalised.encode(), hashlib.sha256).hexdigest()


class EncryptedString(TypeDecorator):
    """Column type that stores Fernet ciphertext and returns plaintext to Python code."""

    impl = String(512)
    cache_ok = True

    def process_bind_param(self, value, dialect):
        return encrypt(value)

    def process_result_value(self, value, dialect):
        return decrypt(value)


_EMAIL_RE = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*(@[A-Za-z0-9.-]+\.[A-Za-z]{2,})")
_PHONE_RE = re.compile(r"(?<!\w)(\+?\d[\d\s().-]{6,}\d)(?!\w)")


def mask_email(email: str | None) -> str | None:
    if not email or "@" not in email:
        return email
    local, domain = email.split("@", 1)
    return f"{local[:1]}***@{domain}"


def mask_phone(phone: str | None) -> str | None:
    if not phone:
        return phone
    digits = re.sub(r"\D", "", phone)
    return f"***{digits[-2:]}" if len(digits) >= 2 else "***"


def redact_pii(text: str) -> str:
    """Mask any emails / phone numbers inside free text (used for logs)."""
    text = _EMAIL_RE.sub(lambda m: f"{m.group(1)}***{m.group(2)}", text)
    return _PHONE_RE.sub(lambda m: mask_phone(m.group(1)), text)
