"""Anmeldung über Keycloak (OpenID Connect, Authorization Code + PKCE S256, vertraulicher Client).

Zwei Anbieter:
- kunden: RAUM5-Kundenkonto (Realm kunden), jeder Kunde bekommt eine eigene Sandbox
- staff:  RAUM5-Team (Realm raum5, MFA erzwingt Keycloak), Superadmin nur laut Allowlist

Das Backend spricht selbst mit Keycloak. Tokens von Keycloak verlassen den Server nicht; der Browser
bekommt nur das eigene, kurzlebige Sitzungs-Cookie.
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import logging
import re
import secrets
import time
from dataclasses import dataclass
from typing import Any
from urllib.parse import unquote, urlencode

import httpx
import jwt

from .config import settings

logger = logging.getLogger(__name__)

PROVIDERS = ("kunden", "staff")
SCOPES = "openid email profile"
LEEWAY_SECONDS = 60
JWKS_MIN_REFRESH_SECONDS = 30
_NEXT = re.compile(r"^/[A-Za-z0-9\-._~/%?=&]*$")


class OIDCError(Exception):
    """Anmeldung gescheitert. `code` ist ein fester Wert für die Oberfläche, nie Eingabe von außen."""

    def __init__(self, code: str, log_message: str = ""):
        super().__init__(log_message or code)
        self.code = code


@dataclass(frozen=True)
class Provider:
    name: str
    issuer: str
    client_id: str
    client_secret: str | None

    @property
    def redirect_uri(self) -> str:
        return f"{settings.public_base}/api/auth/oidc/{self.name}/callback"


def get_provider(name: str) -> Provider:
    if name == "kunden":
        return Provider("kunden", settings.oidc_kunden_issuer.rstrip("/"), settings.oidc_kunden_client_id,
                        settings.oidc_kunden_client_secret)
    if name == "staff":
        return Provider("staff", settings.oidc_staff_issuer.rstrip("/"), settings.oidc_staff_client_id,
                        settings.oidc_staff_client_secret)
    raise OIDCError("unknown_provider")


# Discovery und Schlüssel ------------------------------------------------------------------
_discovery: dict[str, tuple[float, dict[str, Any]]] = {}
_jwks: dict[str, tuple[float, dict[str, jwt.PyJWK]]] = {}


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=settings.oidc_http_timeout_seconds, follow_redirects=False)


async def _get_json(url: str) -> dict[str, Any]:
    async with _client() as client:
        response = await client.get(url, headers={"Accept": "application/json"})
    if response.status_code != 200:
        raise OIDCError("provider_unavailable", f"HTTP {response.status_code} von {url}")
    data = response.json()
    if not isinstance(data, dict):
        raise OIDCError("provider_unavailable", "Antwort ist kein JSON-Objekt")
    return data


async def discovery(provider: Provider) -> dict[str, Any]:
    cached = _discovery.get(provider.issuer)
    if cached and cached[0] > time.monotonic():
        return cached[1]
    try:
        doc = await _get_json(provider.issuer + "/.well-known/openid-configuration")
    except (httpx.HTTPError, ValueError) as exc:
        raise OIDCError("provider_unavailable", f"Discovery: {exc.__class__.__name__}") from exc
    if doc.get("issuer") != provider.issuer:
        raise OIDCError("provider_unavailable", "Discovery: issuer passt nicht")
    for key in ("authorization_endpoint", "token_endpoint", "jwks_uri"):
        if not str(doc.get(key, "")).startswith("https://") and settings.is_production:
            raise OIDCError("provider_unavailable", f"Discovery: {key} fehlt oder ist nicht https")
    _discovery[provider.issuer] = (time.monotonic() + settings.oidc_cache_seconds, doc)
    return doc


async def _load_jwks(uri: str) -> dict[str, jwt.PyJWK]:
    try:
        data = await _get_json(uri)
    except (httpx.HTTPError, ValueError) as exc:
        raise OIDCError("provider_unavailable", f"JWKS: {exc.__class__.__name__}") from exc
    keys: dict[str, jwt.PyJWK] = {}
    for item in data.get("keys", []):
        if not isinstance(item, dict) or item.get("use", "sig") != "sig" or item.get("kty") != "RSA":
            continue
        if item.get("alg") not in (None, "RS256") or not item.get("kid"):
            continue
        try:
            keys[item["kid"]] = jwt.PyJWK(item, algorithm="RS256")
        except jwt.PyJWTError:
            continue
    return keys


async def signing_key(provider: Provider, kid: str) -> jwt.PyJWK:
    doc = await discovery(provider)
    uri = doc["jwks_uri"]
    cached = _jwks.get(uri)
    if cached and kid in cached[1] and cached[0] > time.monotonic():
        return cached[1][kid]
    # Unbekannte kid: Schlüssel neu laden (Schlüsselwechsel), aber nicht öfter als alle 30 s
    if cached and kid not in cached[1] and cached[0] - settings.oidc_cache_seconds + JWKS_MIN_REFRESH_SECONDS > time.monotonic():
        raise OIDCError("invalid_token", "unbekannte kid")
    keys = await _load_jwks(uri)
    _jwks[uri] = (time.monotonic() + settings.oidc_cache_seconds, keys)
    if kid not in keys:
        raise OIDCError("invalid_token", "unbekannte kid")
    return keys[kid]


def staff_allowlisted(subject: str | None, username: str | None) -> bool:
    """Superadmin nur laut Allowlist: sub (bevorzugt) und, falls gesetzt, zusätzlich der Benutzername."""
    subjects = {s.strip() for s in settings.superadmin_staff_subjects if s.strip()}
    usernames = {u.strip().lower() for u in settings.superadmin_staff_usernames if u.strip()}
    if not subjects and not usernames:
        return False
    if subjects and (subject or "") not in subjects:
        return False
    if usernames and (username or "").strip().lower() not in usernames:
        return False
    return True


def clear_caches() -> None:
    _discovery.clear()
    _jwks.clear()


# Ablauf ----------------------------------------------------------------------------------
def safe_next(value: str | None) -> str:
    """Nur relative Pfade innerhalb der App, nie eine fremde Adresse.

    Geprüft wird die dekodierte Form: Ein vorgeschalteter Proxy könnte %2f oder %2e%2e auflösen und aus
    /..%2f..%2frechnungen/ einen Pfad außerhalb der App machen.
    """
    if not value or len(value) > 500 or not _NEXT.match(value):
        return "/"
    decoded = value
    for _ in range(3):
        once = unquote(decoded)
        if once == decoded:
            break
        decoded = once
    else:
        return "/"  # mehrfach kodiert
    path = decoded.split("?", 1)[0]
    if decoded.startswith("//") or "\\" in decoded or any(ord(c) < 32 or ord(c) == 127 for c in decoded):
        return "/"
    if any(segment in (".", "..") for segment in path.split("/")):
        return "/"
    return value


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).rstrip(b"=").decode("ascii")


@dataclass
class StartResult:
    url: str
    state: dict[str, Any]



def google_allowed() -> bool:
    """Anmeldung über Google im Kunden-Realm: aus, solange "google" in LLM_PIPELINE_OIDC_KUNDEN_BLOCKED_IDPS steht."""
    return "google" not in {str(v).strip().lower() for v in settings.oidc_kunden_blocked_idps}

async def start(provider: Provider, next_path: str | None, idp: str | None) -> StartResult:
    doc = await discovery(provider)
    verifier = secrets.token_urlsafe(64)
    state = {
        "state": secrets.token_urlsafe(32),
        "nonce": secrets.token_urlsafe(32),
        "verifier": verifier,
        "provider": provider.name,
        "next": safe_next(next_path),
    }
    params = {
        "response_type": "code",
        "client_id": provider.client_id,
        "redirect_uri": provider.redirect_uri,
        "scope": SCOPES,
        "state": state["state"],
        "nonce": state["nonce"],
        "code_challenge": _b64(hashlib.sha256(verifier.encode("ascii")).digest()),
        "code_challenge_method": "S256",
    }
    if provider.name == "kunden" and idp == "google" and google_allowed():
        params["kc_idp_hint"] = "google"
    return StartResult(doc["authorization_endpoint"] + "?" + urlencode(params), state)


def check_state(stored: dict[str, Any], provider: Provider, returned_state: str | None) -> None:
    if stored.get("provider") != provider.name:
        raise OIDCError("state_mismatch", "Anbieter passt nicht zum Anmeldevorgang")
    if not returned_state or not hmac.compare_digest(str(stored.get("state", "")), returned_state):
        raise OIDCError("state_mismatch", "state passt nicht")


async def exchange_code(provider: Provider, code: str, verifier: str) -> dict[str, Any]:
    doc = await discovery(provider)
    if not provider.client_secret:
        raise OIDCError("provider_unavailable", "Client-Secret fehlt")
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": provider.redirect_uri,
        "code_verifier": verifier,
        "client_id": provider.client_id,
        "client_secret": provider.client_secret,
    }
    try:
        async with _client() as client:
            response = await client.post(doc["token_endpoint"], data=data, headers={"Accept": "application/json"})
    except httpx.HTTPError as exc:
        raise OIDCError("provider_unavailable", f"Token-Endpunkt: {exc.__class__.__name__}") from exc
    if response.status_code != 200:
        raise OIDCError("code_rejected", f"Token-Endpunkt: HTTP {response.status_code}")
    try:
        tokens = response.json()
    except ValueError as exc:
        raise OIDCError("code_rejected", "Token-Antwort ist kein JSON") from exc
    if not isinstance(tokens, dict) or not isinstance(tokens.get("id_token"), str):
        raise OIDCError("code_rejected", "Antwort ohne id_token")
    return tokens


async def verify_id_token(provider: Provider, id_token: str, nonce: str) -> dict[str, Any]:
    try:
        header = jwt.get_unverified_header(id_token)
    except jwt.PyJWTError as exc:
        raise OIDCError("invalid_token", "Kopf nicht lesbar") from exc
    if header.get("alg") != "RS256":
        raise OIDCError("invalid_token", "Algorithmus nicht erlaubt")
    key = await signing_key(provider, str(header.get("kid", "")))
    try:
        claims = jwt.decode(
            id_token,
            key=key.key,
            algorithms=["RS256"],
            audience=provider.client_id,
            issuer=provider.issuer,
            leeway=LEEWAY_SECONDS,
            options={"require": ["exp", "iat", "iss", "aud", "sub"]},
        )
    except jwt.PyJWTError as exc:
        raise OIDCError("invalid_token", exc.__class__.__name__) from exc
    audiences = claims["aud"] if isinstance(claims["aud"], list) else [claims["aud"]]
    azp = claims.get("azp")
    if (len(audiences) > 1 or azp is not None) and azp != provider.client_id:
        raise OIDCError("invalid_token", "azp passt nicht")
    if claims.get("iat", 0) > time.time() + LEEWAY_SECONDS:
        raise OIDCError("invalid_token", "iat liegt in der Zukunft")
    if not nonce or not hmac.compare_digest(str(claims.get("nonce", "")), nonce):
        raise OIDCError("invalid_token", "nonce passt nicht")
    if not isinstance(claims.get("sub"), str) or not claims["sub"]:
        raise OIDCError("invalid_token", "sub fehlt")
    return claims


async def logout_url(provider_name: str | None, id_token: str | None) -> str:
    """Adresse zum Abmelden bei Keycloak; ohne erreichbares Keycloak die Startseite."""
    home = settings.public_base + "/"
    if settings.auth_mode != "oidc" or provider_name not in PROVIDERS:
        return home
    provider = get_provider(provider_name)
    try:
        doc = await discovery(provider)
    except OIDCError:
        return home
    endpoint = doc.get("end_session_endpoint")
    if not endpoint:
        return home
    params = {"client_id": provider.client_id, "post_logout_redirect_uri": home}
    if id_token:
        params["id_token_hint"] = id_token
    return endpoint + "?" + urlencode(params)


__all__ = [
    "OIDCError",
    "PROVIDERS",
    "Provider",
    "StartResult",
    "check_state",
    "clear_caches",
    "discovery",
    "exchange_code",
    "get_provider",
    "logout_url",
    "safe_next",
    "staff_allowlisted",
    "start",
    "verify_id_token",
]
