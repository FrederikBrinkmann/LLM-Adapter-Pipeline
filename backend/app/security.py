"""Passwörter, JWT, API-Keys und Verschlüsselung gespeicherter Zugangsdaten."""
from __future__ import annotations

import base64
import hashlib
import json
import logging
import secrets
from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt
from cryptography.fernet import Fernet, InvalidToken

from .config import settings

logger = logging.getLogger(__name__)

JWT_ALGORITHM = "HS256"
API_KEY_PREFIX = "ilab_"


# Passwörter -----------------------------------------------------------------
def hash_password(password: str) -> str:
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("ascii")


def verify_password(password: str, password_hash: str) -> bool:
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("ascii"))
    except ValueError:
        return False


# JWT --------------------------------------------------------------------------
def create_access_token(user_id: int, extra: dict[str, Any] | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
        **(extra or {}),
    }
    return jwt.encode(payload, settings.secret_key, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    return jwt.decode(token, settings.secret_key, algorithms=[JWT_ALGORITHM])


# API-Keys -------------------------------------------------------------------
def generate_api_key() -> tuple[str, str, str]:
    """Liefert (Klartext-Key, Präfix zur Anzeige, Hash zum Speichern)."""
    raw = API_KEY_PREFIX + secrets.token_urlsafe(32)
    return raw, raw[: len(API_KEY_PREFIX) + 6], hash_api_key(raw)


def hash_api_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


# Verschlüsselung --------------------------------------------------------------
def _fernet() -> Fernet:
    key = settings.encryption_key
    if not key:
        if settings.is_production:
            raise RuntimeError("LLM_PIPELINE_ENCRYPTION_KEY muss in Produktion gesetzt sein")
        # Entwicklung: Schlüssel aus secret_key ableiten, damit lokal nichts konfiguriert werden muss
        key = base64.urlsafe_b64encode(hashlib.sha256(settings.secret_key.encode()).digest()).decode()
    return Fernet(key.encode() if isinstance(key, str) else key)


def encrypt_secret(value: dict[str, Any] | str | None) -> str | None:
    if value is None or value == {} or value == "":
        return None
    raw = value if isinstance(value, str) else json.dumps(value)
    return _fernet().encrypt(raw.encode("utf-8")).decode("ascii")


def decrypt_secret(token: str | None) -> str | None:
    if not token:
        return None
    try:
        return _fernet().decrypt(token.encode("ascii")).decode("utf-8")
    except InvalidToken as exc:
        raise RuntimeError("Gespeicherte Zugangsdaten lassen sich nicht entschlüsseln (falscher Schlüssel?)") from exc


def decrypt_secret_dict(token: str | None) -> dict[str, Any]:
    raw = decrypt_secret(token)
    return json.loads(raw) if raw else {}


def check_production_settings() -> list[str]:
    problems = []
    if settings.is_production:
        if settings.secret_key.startswith("dev-"):
            problems.append("LLM_PIPELINE_SECRET_KEY ist nicht gesetzt")
        if not settings.encryption_key:
            problems.append("LLM_PIPELINE_ENCRYPTION_KEY ist nicht gesetzt")
    return problems


__all__ = [
    "check_production_settings",
    "create_access_token",
    "decode_access_token",
    "decrypt_secret",
    "decrypt_secret_dict",
    "encrypt_secret",
    "generate_api_key",
    "hash_api_key",
    "hash_password",
    "verify_password",
]
