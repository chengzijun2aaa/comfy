from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Dict

from .config import config

COOKIE_NAME = "studio_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600


def _session_secret() -> bytes:
    path = config.data_dir / ".session_secret"
    if path.is_file():
        data = path.read_bytes().strip()
        if len(data) >= 32:
            return data
    fresh = secrets.token_hex(32).encode("ascii")
    config.ensure_dirs()
    path.write_bytes(fresh)
    return fresh


def hash_password(password: str, salt: str | None = None) -> str:
    salt_hex = salt or secrets.token_hex(16)
    dk = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"), bytes.fromhex(salt_hex), 120_000)
    return f"pbkdf2_sha256${salt_hex}${dk.hex()}"


def verify_password(password: str, stored: str) -> bool:
    if not stored:
        return True
    if stored.startswith("pbkdf2_sha256$"):
        parts = stored.split("$")
        if len(parts) != 3:
            return False
        expected = hash_password(password, salt=parts[1])
        return hmac.compare_digest(expected, stored)
    # Fallback constant-time comparison for legacy env plain password
    return hmac.compare_digest(password.encode("utf-8"), stored.encode("utf-8"))


def password_fingerprint(stored: str) -> str:
    return hashlib.sha256(stored.encode("utf-8")).hexdigest()[:16]


def issue_session_token(stored_password_hash: str) -> str:
    exp = int(time.time()) + SESSION_TTL_SECONDS
    fp = password_fingerprint(stored_password_hash)
    payload = f"{exp}.{fp}"
    sig = hmac.new(_session_secret(), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return f"{payload}.{sig}"


def verify_session_token(token: str, stored_password_hash: str) -> bool:
    if not stored_password_hash:
        return True
    if not token or token.count(".") != 2:
        return False
    exp_s, fp, sig = token.split(".", 2)
    try:
        exp = int(exp_s)
    except ValueError:
        return False
    if exp < int(time.time()):
        return False
    if not hmac.compare_digest(fp, password_fingerprint(stored_password_hash)):
        return False
    payload = f"{exp_s}.{fp}"
    expected_sig = hmac.new(_session_secret(), payload.encode("ascii"), hashlib.sha256).hexdigest()
    return hmac.compare_digest(sig, expected_sig)


def is_auth_enabled(settings: Dict[str, str]) -> bool:
    return bool((settings.get("studio_access_password") or "").strip())


def is_public_path(path: str) -> bool:
    if path in ("/api/health", "/api/auth/status", "/api/auth/login", "/api/auth/logout", "/favicon.ico", "/login"):
        return True
    if path.startswith("/static/") or path.startswith("/share/") or path.startswith("/api/share/"):
        return True
    return False
