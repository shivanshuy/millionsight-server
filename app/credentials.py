import hashlib
import hmac
import re
import secrets
from datetime import datetime, timedelta, timezone

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerifyMismatchError

from app.config import settings

hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=2, hash_len=32, salt_len=16)
DUMMY_HASH = hasher.hash("millionsight-dummy-password")

COMMON_PASSWORDS = {
    "password",
    "password123",
    "password12",
    "1234567890",
    "123456789",
    "qwerty1234",
    "admin12345",
    "adminadmin",
    "millionsight",
    "letmein123",
}

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def utcnow() -> datetime:
    return datetime.now(timezone.utc).replace(tzinfo=None)


def normalize_email(email: str) -> str:
    return email.strip().lower()


def normalize_username(username: str) -> str:
    return username.strip().lower()


def hash_password(password: str) -> str:
    return hasher.hash(password)


def verify_password(password_hash: str, password: str) -> bool:
    try:
        return hasher.verify(password_hash, password)
    except (VerifyMismatchError, InvalidHashError):
        return False


def dummy_verify(password: str) -> None:
    verify_password(DUMMY_HASH, password)


def password_needs_rehash(password_hash: str) -> bool:
    try:
        return hasher.check_needs_rehash(password_hash)
    except InvalidHashError:
        return True


def validate_new_password(password: str, *, username: str, email: str) -> str | None:
    if len(password) < 10:
        return "Password must be at least 10 characters"
    if len(password) > 128:
        return "Password must be at most 128 characters"
    lowered = password.lower()
    if lowered in COMMON_PASSWORDS:
        return "Choose a less common password"
    if username and username.lower() in lowered:
        return "Password cannot contain the username"
    local = email.split("@", 1)[0].lower() if email else ""
    if local and len(local) >= 3 and local in lowered:
        return "Password cannot contain the email name"
    return None


def validate_email(email: str) -> bool:
    return bool(EMAIL_RE.match(email)) and len(email) <= 200


def new_session_token() -> str:
    return secrets.token_urlsafe(32)


def hash_session_token(token: str) -> str:
    return hmac.new(
        settings.session_pepper.encode("utf-8"),
        token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def session_expiry() -> datetime:
    return utcnow() + timedelta(hours=settings.session_hours)


def reset_expiry() -> datetime:
    return utcnow() + timedelta(minutes=settings.reset_minutes)


def lock_until() -> datetime:
    return utcnow() + timedelta(minutes=settings.lockout_minutes)
