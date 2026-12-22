"""REST-, Webhook- und Demo-Konnektor."""
from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import datetime, timezone
from typing import Any, Literal, Optional

import httpx
from pydantic import BaseModel, ConfigDict, Field, HttpUrl

from ..config import settings
from ..db import Connector, ConnectorType
from ..net_guard import BlockedTarget, check_url_static, pin_url
from ..security import decrypt_secret_dict
from .base import DeliveryError, DeliveryResult, reference_from

AuthType = Literal["none", "bearer", "basic", "api_key", "oauth2_client_credentials"]
SIGNATURE_HEADER = "X-Inbound-Signature"
DEMO_MAX_PAYLOAD_BYTES = 64_000  # gleiche Grenze wie im ticket_service
TIMESTAMP_HEADER = "X-Inbound-Timestamp"


class _Cfg(BaseModel):
    model_config = ConfigDict(extra="forbid")


class AuthConfig(_Cfg):
    type: AuthType = "none"
    header_name: str = "X-API-Key"  # bei api_key
    username: Optional[str] = None  # bei basic
    token_url: Optional[HttpUrl] = None  # bei oauth2
    client_id: Optional[str] = None
    scope: Optional[str] = None


class RestConfig(_Cfg):
    url: HttpUrl
    method: Literal["POST", "PUT", "PATCH"] = "POST"
    headers: dict[str, str] = Field(default_factory=dict)
    auth: AuthConfig = Field(default_factory=AuthConfig)
    success_codes: list[int] = Field(default_factory=lambda: [200, 201, 202, 204])
    timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    reference_path: Optional[str] = Field(default=None, description="Pfad zur ID in der Antwort, z. B. data.id")
    send_idempotency_key: bool = True


class WebhookConfig(_Cfg):
    url: HttpUrl
    headers: dict[str, str] = Field(default_factory=dict)
    timeout_seconds: float = Field(default=15.0, gt=0, le=120)
    event: str = "case.created"


class DemoConfig(_Cfg):
    collection: str = Field(pattern=r"^[a-z][a-z0-9_]{1,40}$")


CONFIG_MODELS: dict[ConnectorType, type[_Cfg]] = {
    ConnectorType.REST: RestConfig,
    ConnectorType.WEBHOOK: WebhookConfig,
    ConnectorType.DEMO: DemoConfig,
}

# Geheimnisse je Typ (werden verschlüsselt gespeichert und nie zurückgegeben)
SECRET_KEYS: dict[ConnectorType, tuple[str, ...]] = {
    ConnectorType.REST: ("token", "password", "api_key", "client_secret"),
    ConnectorType.WEBHOOK: ("signing_secret",),
    ConnectorType.DEMO: (),
}


def validate_connector_config(ctype: ConnectorType, config: dict[str, Any]) -> dict[str, Any]:
    """Prüft die Konfiguration; Adressen von Kundensystemen dürfen nicht ins interne Netz zeigen."""
    data = CONFIG_MODELS[ctype].model_validate(config).model_dump(mode="json")
    urls = [data.get("url"), (data.get("auth") or {}).get("token_url")]
    for url in filter(None, urls):
        check_url_static(str(url))  # wirft BlockedTarget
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
        return {auth.header_name: secrets["api_key"]}, None
    if auth.type == "basic":
        return {}, httpx.BasicAuth(auth.username or "", secrets.get("password") or "")
    if auth.type == "oauth2_client_credentials":
        return {"Authorization": f"Bearer {await _oauth_token(connector, auth, secrets)}"}, None
    return {}, None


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
    body = _parse_body(response)
    if response.status_code not in success_codes:
        retryable = response.status_code in (408, 425, 429) or response.status_code >= 500
        raise DeliveryError(
            f"Zielsystem antwortete mit HTTP {response.status_code}",
            retryable=retryable,
            status_code=response.status_code,
            body=body,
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


async def deliver(connector: Connector, payload: dict[str, Any], idempotency_key: str) -> DeliveryResult:
    secrets = decrypt_secret_dict(connector.secrets_encrypted)
    base_headers = {"Content-Type": "application/json", "User-Agent": "InboundLab/1.0"}

    if connector.type == ConnectorType.REST:
        cfg = RestConfig.model_validate(connector.config)
        auth_headers, auth = await _auth_headers(connector, cfg, secrets)
        headers = {**base_headers, **cfg.headers, **auth_headers}
        if cfg.send_idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        return await _send(
            cfg.method,
            str(cfg.url),
            content=json.dumps(payload, ensure_ascii=False, default=str).encode("utf-8"),
            headers=headers,
            timeout=cfg.timeout_seconds,
            auth=auth,
            success_codes=cfg.success_codes,
            reference_path=cfg.reference_path,
        )

    if connector.type == ConnectorType.WEBHOOK:
        cfg_w = WebhookConfig.model_validate(connector.config)
        envelope = {
            "id": idempotency_key,
            "event": cfg_w.event,
            "created_at": datetime.now(timezone.utc).isoformat(),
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


__all__ = [
    "CONFIG_MODELS",
    "SECRET_KEYS",
    "SIGNATURE_HEADER",
    "TIMESTAMP_HEADER",
    "deliver",
    "sign_webhook",
    "validate_connector_config",
    "verify_webhook",
]
