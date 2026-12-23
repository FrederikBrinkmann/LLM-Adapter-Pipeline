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

from ..config import settings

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
# Sitzung und Anmeldevorgang nutzen denselben Schlüssel, aber verschiedene Typen: ein Token
# des einen lässt sich nie als das andere verwenden.
SESSION_TOKEN = "session"
STATE_TOKEN = "oidc_state"


def _encode(payload: dict[str, Any], typ: str, minutes: int) -> str:
    now = datetime.now(timezone.utc)
    claims = {**payload, "typ": typ, "iat": now, "exp": now + timedelta(minutes=minutes)}
    return jwt.encode(claims, settings.secret_key, algorithm=JWT_ALGORITHM)


def _decode(token: str, typ: str) -> dict[str, Any]:
    payload = jwt.decode(token, settings.secret_key, algorithms=[JWT_ALGORITHM], options={"require": ["exp", "iat"]})
    if payload.get("typ") != typ:
        raise jwt.InvalidTokenError("falscher Token-Typ")
    return payload


def create_access_token(user_id: int, extra: dict[str, Any] | None = None) -> str:
    return _encode({**(extra or {}), "sub": str(user_id)}, SESSION_TOKEN, settings.access_token_minutes)


def decode_access_token(token: str) -> dict[str, Any]:
    return _decode(token, SESSION_TOKEN)


def create_state_token(payload: dict[str, Any]) -> str:
    return _encode(payload, STATE_TOKEN, settings.oidc_state_minutes)


def decode_state_token(token: str) -> dict[str, Any]:
    return _decode(token, STATE_TOKEN)


# API-Keys -------------------------------------------------------------------
def generate_api_key() -> tuple[str, str, str]:
    """Liefert (Klartext-Key, Präfix zur Anzeige, Hash zum Speichern)."""
    raw = API_KEY_PREFIX + secrets.token_urlsafe(32)
    return raw, raw[: len(API_KEY_PREFIX) + 6], hash_api_key(raw)


def hash_api_key(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def hash_token(raw: str) -> str:
    """Einmal-Tokens (Einladungen) werden nur als Hash gespeichert."""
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
        if len(settings.secret_key) < 32:
            problems.append("LLM_PIPELINE_SECRET_KEY ist kürzer als 32 Zeichen")
        if settings.auth_mode == "password" and not settings.allow_password_auth_in_production:
            problems.append("Passwort-Anmeldung ist in Produktion nicht erlaubt (LLM_PIPELINE_AUTH_MODE=oidc setzen "
                            "oder ausdrücklich LLM_PIPELINE_ALLOW_PASSWORD_AUTH_IN_PRODUCTION=true)")
        if settings.llm_fallback_to_mock:
            problems.append("LLM_PIPELINE_LLM_FALLBACK_TO_MOCK ist in Produktion nicht erlaubt (Ersatzantworten "
                            "statt echter Auswertung)")
        if settings.llm_record_dir:
            problems.append("LLM_PIPELINE_LLM_RECORD_DIR ist in Produktion nicht erlaubt (schreibt Mail-Auszüge und "
                            "Ergebnisse ohne Löschfrist auf die Platte)")
        if settings.auth_mode == "oidc":
            if not settings.public_base.startswith("https://"):
                problems.append("LLM_PIPELINE_PUBLIC_BASE_URL muss mit https:// beginnen")
            if not settings.oidc_kunden_client_secret:
                problems.append("LLM_PIPELINE_OIDC_KUNDEN_CLIENT_SECRET ist nicht gesetzt")
            if not settings.oidc_staff_client_secret:
                problems.append("LLM_PIPELINE_OIDC_STAFF_CLIENT_SECRET ist nicht gesetzt")
            if not settings.demo_target_token:
                problems.append("LLM_PIPELINE_DEMO_TARGET_TOKEN ist nicht gesetzt")
    return problems


__all__ = [
    "check_production_settings",
    "create_access_token",
    "create_state_token",
    "decode_access_token",
    "decode_state_token",
    "decrypt_secret",
    "decrypt_secret_dict",
    "encrypt_secret",
    "generate_api_key",
    "hash_api_key",
    "hash_password",
    "hash_token",
    "verify_password",
]
