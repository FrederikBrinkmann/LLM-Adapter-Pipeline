"""REST-, Webhook- und Demo-Konnektor."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
from typing import Any, Literal, Optional
from urllib.parse import parse_qsl, urlsplit

import httpx
from pydantic import BaseModel, ConfigDict, Field, HttpUrl, model_validator

from ..config import settings
from ..db import Connector, ConnectorType
from ..net_guard import BlockedTarget, check_url_static, pin_url
from ..security import decrypt_secret_dict
from .base import DeliveryError, DeliveryResult, reference_from

AuthType = Literal["none", "bearer", "basic", "api_key", "oauth2_client_credentials"]
SIGNATURE_HEADER = "X-Inbound-Signature"
DEMO_MAX_PAYLOAD_BYTES = 64_000  # gleiche Grenze wie im ticket_service
TIMESTAMP_HEADER = "X-Inbound-Timestamp"
WEBHOOK_SCHEMA_VERSION = 1  # Aufbau des Webhook-Umschlags (docs/webhook.md); neue Felder erhöhen ihn nicht
RETRY_AFTER_MAX_SECONDS = 3600


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AuthConfig(_Cfg):
    type: AuthType = "none"
    header_name: str = "X-API-Key"  # bei api_key
    prefix: str = Field(default="", max_length=40, description="Vor den API-Key gesetzt, z. B. 'Token token='")
    username: Optional[str] = None  # bei basic
    token_url: Optional[HttpUrl] = None  # bei oauth2
    client_id: Optional[str] = None
    scope: Optional[str] = None


class TemplateRef(_Cfg):
    """Aus welcher Vorlage der Konnektor stammt (connectors/templates.py) und mit welchen Angaben."""
    id: str
    values: dict[str, Any] = Field(default_factory=dict)


class RestConfig(_Cfg):
    url: Optional[HttpUrl] = None
    method: Literal["POST", "PUT", "PATCH"] = "POST"
    headers: dict[str, str] = Field(default_factory=dict)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    success_codes: list[int] = Field(default_factory=lambda: [200, 201, 202, 204])
    timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    reference_path: Optional[str] = Field(default=None, description="Pfad zur ID in der Antwort, z. B. data.id")
    send_idempotency_key: bool = True
    # Adresse steht verschlüsselt im Geheimnis "url" (z. B. Webhook-Adressen mit Signatur im Query-String)
    url_secret: bool = False
    check_url: Optional[HttpUrl] = Field(default=None, description="GET-Adresse für den Verbindungstest")
    template: Optional[TemplateRef] = None

    @model_validator(mode="after")
    def _url_given(self) -> "RestConfig":
        if self.url is None and not self.url_secret:
            raise ValueError("url fehlt")
        return self


class WebhookConfig(_Cfg):
    url: HttpUrl
    headers: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    event: str = "case.created"
    template: Optional[TemplateRef] = None


class DemoConfig(_Cfg):
    collection: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")


CONFIG_MODELS: dict[ConnectorType, type[_Cfg]] = {
    ConnectorType.REST: RestConfig,
    ConnectorType.WEBHOOK: WebhookConfig,
    ConnectorType.DEMO: DemoConfig,
}

# Geheimnisse je Typ (werden verschlüsselt gespeichert und nie zurückgegeben)
SECRET_KEYS: dict[ConnectorType, tuple[str, ...]] = {
    ConnectorType.REST: ("token", "password", "api_key", "client_secret", "url"),
    ConnectorType.WEBHOOK: ("signing_secret",),
    ConnectorType.DEMO: (),
}


def validate_connector_config(ctype: ConnectorType, config: dict[str, Any]) -> dict[str, Any]:
    """Prüft die Konfiguration; Adressen von Kundensystemen dürfen nicht ins interne Netz zeigen."""
    data = CONFIG_MODELS[ctype].model_validate(config).model_dump(mode="json")
    urls = [data.get("url"), data.get("check_url"), (data.get("auth") or {}).get("token_url")]
    for url in filter(None, urls):
        check_url_static(str(url))  # wirft BlockedTarget
    if data.get("template"):
        from .templates import validate_template_ref

        data["template"] = validate_template_ref(ctype, data["template"])
    return data


async def _guarded(client: httpx.AsyncClient, method: str, url: str, **kwargs: Any) -> httpx.Response:
    """Anfrage an ein Kundensystem: Ziel vorher prüfen, an die geprüfte IP senden, keine Weiterleitungen."""
    try:
        target = await pin_url(url)
    except BlockedTarget as exc:
        raise DeliveryError(str(exc), retryable=False) from exc
    headers = dict(kwargs.pop("headers", None) or {})
    extensions = {}
    if target.host_header:
        headers["Host"] = target.host_header
    if target.sni_hostname:
        extensions["sni_hostname"] = target.sni_hostname
    return await client.request(method, target.url, headers=headers, extensions=extensions,
                                follow_redirects=False, **kwargs)


def sign_webhook(secret: str, timestamp: str, body: bytes) -> str:
    digest = hmac.new(secret.encode("utf-8"), timestamp.encode("ascii") + b"." + body, hashlib.sha256)
    return "sha256=" + digest.hexdigest()


def verify_webhook(secret: str, timestamp: str, body: bytes, signature: str, tolerance: int = 300) -> bool:
    """So prüft das Zielsystem die Signatur (siehe docs/webhook.md)."""
    if abs(time.time() - int(timestamp)) > tolerance:
        return False
    return hmac.compare_digest(sign_webhook(secret, timestamp, body), signature)


_token_cache: dict[int, tuple[str, float]] = {}


async def _oauth_token(connector: Connector, auth: AuthConfig, secrets: dict[str, Any]) -> str:
    cached = _token_cache.get(connector.id or 0)
    if cached and cached[1] > time.time() + 30:
        return cached[0]
    if not auth.token_url or not auth.client_id or not secrets.get("client_secret"):
        raise DeliveryError("OAuth2: token_url, client_id oder client_secret fehlt", retryable=False)
    data = {"grant_type": "client_credentials", "client_id": auth.client_id, "client_secret": secrets["client_secret"]}
    if auth.scope:
        data["scope"] = auth.scope
    async with httpx.AsyncClient(timeout=15, follow_redirects=False) as client:
        try:
            response = await _guarded(client, "POST", str(auth.token_url), data=data)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise DeliveryError(f"OAuth2-Token konnte nicht geholt werden: {exc.__class__.__name__}",
                                retryable=True) from exc
    payload = response.json()
    token = payload.get("access_token")
    if not token:
        raise DeliveryError("OAuth2: Antwort ohne access_token", retryable=False)
    _token_cache[connector.id or 0] = (token, time.time() + float(payload.get("expires_in", 300)))
    return token


async def _auth_headers(connector: Connector, cfg: RestConfig, secrets: dict[str, Any]) -> tuple[dict[str, str], Any]:
    auth = cfg.auth
    if auth.type == "bearer":
        if not secrets.get("token"):
            raise DeliveryError("Bearer-Token fehlt", retryable=False)
        return {"Authorization": f"Bearer {secrets['token']}"}, None
    if auth.type == "api_key":
        if not secrets.get("api_key"):
            raise DeliveryError("API-Key fehlt", retryable=False)
        return {auth.header_name: auth.prefix + secrets["api_key"]}, None
    if auth.type == "basic":
        return {}, httpx.BasicAuth(auth.username or "", secrets.get("password") or "")
    if auth.type == "oauth2_client_credentials":
        return {"Authorization": f"Bearer {await _oauth_token(connector, auth, secrets)}"}, None
    return {}, None


def _redact(value: Any, secrets: tuple[str, ...]) -> Any:
    """Geheimnisse, die ein Zielsystem in seiner Antwort zurückspiegelt, nie speichern oder anzeigen."""
    if not secrets:
        return value
    if isinstance(value, str):
        for secret in secrets:
            value = value.replace(secret, "***")
        return value
    if isinstance(value, dict):
        return {k: _redact(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v, secrets) for v in value]
    return value


def _secret_values(secrets: dict[str, Any]) -> tuple[str, ...]:
    values = [v for v in secrets.values() if isinstance(v, str) and len(v) >= 4]
    for value in list(values):
        if value.startswith(("https://", "http://")):  # Adresse mit Signatur: auch die Teile im Query-String
            values += [v for _, v in parse_qsl(urlsplit(value).query) if len(v) >= 8]
    return tuple(sorted(set(values), key=len, reverse=True))


def retry_after_seconds(value: str | None, now: datetime | None = None) -> float | None:
    """Header Retry-After: Sekunden oder HTTP-Datum; begrenzt auf eine Stunde."""
    if not value or not value.strip():
        return None
    try:
        seconds = float(value.strip())
    except ValueError:
        try:
            when = parsedate_to_datetime(value.strip())
        except (TypeError, ValueError):
            return None
        if when.tzinfo is None:
            when = when.replace(tzinfo=timezone.utc)
        seconds = (when - (now or datetime.now(timezone.utc))).total_seconds()
    if seconds != seconds:  # NaN
        return None
    return max(0.0, min(seconds, float(RETRY_AFTER_MAX_SECONDS)))


def _status_message(code: int, retry_after: float | None) -> str:
    if code == 401:
        return "Zielsystem lehnt die Anmeldung ab (HTTP 401): Zugangsdaten prüfen"
    if code == 403:
        return "Zielsystem verweigert den Zugriff (HTTP 403): Berechtigungen des Zugangs prüfen"
    if code == 429:
        wait = f", nächster Versuch frühestens in {int(retry_after)} s" if retry_after is not None else ""
        return f"Zielsystem drosselt die Anfragen (HTTP 429){wait}"
    return f"Zielsystem antwortete mit HTTP {code}"


def _parse_body(response: httpx.Response) -> dict[str, Any]:
    if not response.content:
        return {}
    try:
        body = response.json()
    except ValueError:
        return {"text": response.text[:2000]}
    return body if isinstance(body, dict) else {"data": body}


async def _send(
    method: str,
    url: str,
    *,
    content: bytes,
    headers: dict[str, str],
    timeout: float,
    auth: Any = None,
    success_codes: list[int],
    reference_path: str | None = None,
    guarded: bool = True,
    redact: tuple[str, ...] = (),
) -> DeliveryResult:
    async with httpx.AsyncClient(timeout=timeout, follow_redirects=False) as client:
        try:
            if guarded:
                response = await _guarded(client, method, url, content=content, headers=headers, auth=auth)
            else:
                response = await client.request(method, url, content=content, headers=headers, auth=auth)
        except httpx.TimeoutException as exc:
            raise DeliveryError("Zeitüberschreitung beim Zielsystem", retryable=True) from exc
        except httpx.TransportError as exc:
            raise DeliveryError(f"Verbindung zum Zielsystem fehlgeschlagen ({exc.__class__.__name__})",
                                retryable=True) from exc
    body = _redact(_parse_body(response), redact)
    if response.status_code not in success_codes:
        retryable = response.status_code in (408, 425, 429) or response.status_code >= 500
        retry_after = retry_after_seconds(response.headers.get("Retry-After")) if retryable else None
        raise DeliveryError(
            _status_message(response.status_code, retry_after),
            retryable=retryable,
            status_code=response.status_code,
            body=body,
            retry_after=retry_after,
        )
    return DeliveryResult(response.status_code, body, reference_from(body, reference_path))


def _tenant_namespace(tenant_id: int) -> str:
    """Das Demo-Zielsystem legt die Datensätze je Mandant unter einem eigenen Namensraum ab."""
    from ..db import Tenant, get_session
    from ..services.tenants import demo_namespace

    with get_session() as session:
        tenant = session.get(Tenant, tenant_id)
        if tenant is None:
            raise DeliveryError("Mandant fehlt", retryable=False)
        return demo_namespace(session, tenant)


def _rest_url(cfg: RestConfig, secrets: dict[str, Any]) -> str:
    if cfg.url_secret:
        if not secrets.get("url"):
            raise DeliveryError("Adresse des Zielsystems fehlt (Geheimnis „url“)", retryable=False)
        return str(secrets["url"])
    return str(cfg.url)


async def deliver(connector: Connector, payload: dict[str, Any], idempotency_key: str, *,
                  job: dict[str, Any] | None = None) -> DeliveryResult:
    """Stellt einen Vorgang zu. job: Angaben zum Vorgang ohne Inhalte (Nummer, Link, Kategorie, Priorität)
    für den Webhook-Umschlag."""
    secrets = decrypt_secret_dict(connector.secrets_encrypted)
    redact = _secret_values(secrets)
    base_headers = {"Content-Type": "application/json", "User-Agent": "InboundLab/1.0"}

    if connector.type == ConnectorType.REST:
        cfg = RestConfig.model_validate(connector.config)
        auth_headers, auth = await _auth_headers(connector, cfg, secrets)
        headers = {**base_headers, **cfg.headers, **auth_headers}
        if cfg.send_idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return await _send(
            cfg.method,
            _rest_url(cfg, secrets),
            content=json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"),
            headers=headers,
            timeout=cfg.timeout_seconds,
            auth=auth,
            success_codes=cfg.success_codes,
            reference_path=cfg.reference_path,
            redact=redact,
        )

    if connector.type == ConnectorType.WEBHOOK:
        cfg_w = WebhookConfig.model_validate(connector.config)
        envelope = {
            "schema_version": WEBHOOK_SCHEMA_VERSION,
            "id": idempotency_key,
            "event": cfg_w.event,
            "created_at": datetime.now(timezone.utc).isoformat(),
            **({"job": job} if job else {}),
            "data": payload,
        }
        body = json.dumps(envelope, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8")
        headers = {**base_headers, **cfg_w.headers, "Idempotency-Key": idempotency_key}
        secret = secrets.get("signing_secret")
        if secret:
            timestamp = str(int(time.time()))
            headers[TIMESTAMP_HEADER] = timestamp
            headers[SIGNATURE_HEADER] = sign_webhook(secret, timestamp, body)
        return await _send(
            "POST",
            str(cfg_w.url),
            content=body,
            headers=headers,
            timeout=cfg_w.timeout_seconds,
            success_codes=[200, 201, 202, 204],
            redact=redact,
        )

    if connector.type == ConnectorType.DEMO:
        cfg_d = DemoConfig.model_validate(connector.config)
        content = json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8")
        if len(content) > DEMO_MAX_PAYLOAD_BYTES:
            raise DeliveryError(f"Datensatz zu groß für das Demo-Zielsystem (höchstens {DEMO_MAX_PAYLOAD_BYTES // 1000} kB)",
                                retryable=False)
        headers = {**base_headers, "Idempotency-Key": idempotency_key,
                   "X-Tenant": _tenant_namespace(connector.tenant_id)}
        if settings.demo_target_token:
            headers["Authorization"] = f"Bearer {settings.demo_target_token}"
        url = f"{settings.demo_target_base_url.rstrip('/')}/collections/{cfg_d.collection}/records"
        return await _send(
            "POST",
            url,
            content=content,
            headers=headers,
            timeout=15,
            success_codes=[200, 201],
            guarded=False,  # eingebautes Demo-Zielsystem im internen Netz
        )

    raise DeliveryError(f"Unbekannter Konnektor-Typ {connector.type}", retryable=False)


async def check_connection(connector: Connector) -> DeliveryResult:
    """Verbindungstest ohne Datensatz: GET auf die Prüfadresse (z. B. /users/me) mit der hinterlegten Anmeldung."""
    if connector.type != ConnectorType.REST:
        raise DeliveryError("Für diesen Typ gibt es keinen Verbindungstest ohne Datensatz", retryable=False)
    cfg = RestConfig.model_validate(connector.config)
    if not cfg.check_url:
        raise DeliveryError("Keine Prüfadresse eingestellt", retryable=False)
    secrets = decrypt_secret_dict(connector.secrets_encrypted)
    auth_headers, auth = await _auth_headers(connector, cfg, secrets)
    headers = {"Accept": "application/json", "User-Agent": "InboundLab/1.0", **cfg.headers, **auth_headers}
    return await _send("GET", str(cfg.check_url), content=b"", headers=headers, timeout=cfg.timeout_seconds,
                       auth=auth, success_codes=[200], redact=_secret_values(secrets))


__all__ = [
    "CONFIG_MODELS",
    "SECRET_KEYS",
    "SIGNATURE_HEADER",
    "TIMESTAMP_HEADER",
    "WEBHOOK_SCHEMA_VERSION",
    "check_connection",
    "deliver",
    "retry_after_seconds",
    "sign_webhook",
    "validate_connector_config",
    "verify_webhook",
]
