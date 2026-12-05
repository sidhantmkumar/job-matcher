"""Password hashing, JWT access tokens and a simple login brute-force limiter."""
import base64
import hashlib
import hmac
import os
import threading
import time
from collections import defaultdict, deque
from datetime import datetime, timedelta, timezone

import jwt

from app.config import get_settings

JWT_ALGORITHM = "HS256"

# scrypt (Python standard library): memory-hard password hashing, OWASP-recommended parameters.
# Stored as "scrypt$N$r$p$<salt>$<hash>" so parameters can be raised later without breaking old hashes.
_SCRYPT_N, _SCRYPT_R, _SCRYPT_P, _KEY_LEN = 2**14, 8, 1, 64


def _b64(data: bytes) -> str:
    return base64.b64encode(data).decode()


def hash_password(password: str) -> str:
    salt = os.urandom(16)
    key = hashlib.scrypt(password.encode(), salt=salt, n=_SCRYPT_N, r=_SCRYPT_R, p=_SCRYPT_P, dklen=_KEY_LEN)
    return f"scrypt${_SCRYPT_N}${_SCRYPT_R}${_SCRYPT_P}${_b64(salt)}${_b64(key)}"


def verify_password(password: str, password_hash: str) -> bool:
    try:
        algo, n, r, p, salt_b64, key_b64 = password_hash.split("$")
        if algo != "scrypt":
            return False
        expected = base64.b64decode(key_b64)
        key = hashlib.scrypt(
            password.encode(), salt=base64.b64decode(salt_b64), n=int(n), r=int(r), p=int(p), dklen=len(expected)
        )
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(key, expected)  # constant-time comparison


def create_access_token(user_id: str, role: str) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "role": role,
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict | None:
    """Returns the payload, or None if the token is invalid or expired."""
    try:
        return jwt.decode(token, get_settings().secret_key, algorithms=[JWT_ALGORITHM])
    except jwt.PyJWTError:
        return None


class LoginLimiter:
    """Blocks an email after too many failed logins in a time window.

    In-memory and per-process: enough for one API container. With several API replicas
    this would move to Redis or the database.
    """

    def __init__(self, max_failures: int = 5, window_seconds: int = 15 * 60):
        self.max_failures = max_failures
        self.window = window_seconds
        self._failures: dict[str, deque] = defaultdict(deque)
        self._lock = threading.Lock()

    def _prune(self, key: str, now: float) -> deque:
        q = self._failures[key]
        while q and now - q[0] > self.window:
            q.popleft()
        return q

    def is_blocked(self, email: str) -> bool:
        with self._lock:
            return len(self._prune(email.lower(), time.monotonic())) >= self.max_failures

    def record_failure(self, email: str) -> None:
        with self._lock:
            now = time.monotonic()
            self._prune(email.lower(), now).append(now)

    def reset(self, email: str) -> None:
        with self._lock:
            self._failures.pop(email.lower(), None)


login_limiter = LoginLimiter()
