from __future__ import annotations

import json
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError, field_validator
from sqlmodel import select

from .. import ratelimit
from ..audit import audit_principal
from ..connectors import SECRET_KEYS, DeliveryError, deliver, validate_connector_config
from ..connectors import templates as catalog
from ..connectors.http import check_connection
from ..db import Connector, ConnectorType, utcnow
from ..deps import AdminPrincipal, DbSession, ReviewerPrincipal
from ..net_guard import BlockedTarget, check_url_static
from ..security import decrypt_secret_dict, encrypt_secret
from ..services.limits import enforce
from .serializers import connector_out

router = APIRouter(prefix="/connectors", tags=["connectors"])


class ConnectorCreate(BaseModel):
    name: str = Field(min_length=2)
    type: ConnectorType
    config: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, Optional[str]] = Field(default_factory=dict)


class ConnectorUpdate(BaseModel):
    name: Optional[str] = None
    config: Optional[dict[str, Any]] = None
    secrets: Optional[dict[str, Optional[str]]] = Field(
        default=None, description="Nur gesetzte Schlüssel ändern sich; null löscht einen Wert"
    )
    active: Optional[bool] = None


TEST_PAYLOAD_MAX_BYTES = 64_000


class ConnectorTest(BaseModel):
    payload: dict[str, Any] = Field(
        default_factory=lambda: {"test": True, "summary": "Testvorgang von Inbound Lab", "fields": {}}
    )

    @field_validator("payload")
    @classmethod
    def _size(cls, value: dict[str, Any]) -> dict[str, Any]:
        if len(json.dumps(value, ensure_ascii=False, default=str).encode("utf-8")) > TEST_PAYLOAD_MAX_BYTES:
            raise ValueError(f"Probe-Payload zu groß (höchstens {TEST_PAYLOAD_MAX_BYTES // 1000} kB)")
        return value


class TemplateCreate(BaseModel):
    template: str
    name: str = Field(min_length=2, max_length=120)
    values: dict[str, Any] = Field(default_factory=dict)
    secrets: dict[str, Optional[str]] = Field(default_factory=dict)
    active: bool = True


class TemplateUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    values: Optional[dict[str, Any]] = None
    secrets: Optional[dict[str, Optional[str]]] = Field(
        default=None, description="Nur gesetzte Schlüssel ändern sich; null löscht einen Wert"
    )
    active: Optional[bool] = None


def _get(session, tenant_id: int, connector_id: int) -> Connector:
    connector = session.get(Connector, connector_id)
    if connector is None or connector.tenant_id != tenant_id:
        raise HTTPException(404, "Konnektor nicht gefunden")
    return connector


def _check_config(ctype: ConnectorType, config: dict[str, Any]) -> dict[str, Any]:
    try:
        return validate_connector_config(ctype, config)
    except ValidationError as exc:
        errors = [{"loc": ".".join(str(p) for p in e["loc"]), "msg": e["msg"]} for e in exc.errors(include_url=False)]
        raise HTTPException(422, {"message": "Konfiguration ist ungültig", "errors": errors}) from exc
    except BlockedTarget as exc:
        raise HTTPException(422, {"code": "blocked_target", "message": str(exc)}) from exc
    except catalog.TemplateError as exc:
        raise HTTPException(422, {"code": "unknown_template", "message": str(exc)}) from exc


def _template(template_id: str) -> catalog.Template:
    try:
        return catalog.get_template(template_id)
    except catalog.TemplateError as exc:
        raise HTTPException(404, {"code": "unknown_template", "message": str(exc)}) from exc


def _template_config(template: catalog.Template, values: dict[str, Any]) -> dict[str, Any]:
    try:
        config = catalog.config_from_template(template, values)
    except ValidationError as exc:
        errors = [{"loc": ".".join(str(p) for p in e["loc"]), "msg": e["msg"]} for e in exc.errors(include_url=False)]
        raise HTTPException(422, {"message": "Angaben sind unvollständig", "errors": errors}) from exc
    return _check_config(template.type, config)


def _template_secrets(template: catalog.Template, current: dict[str, Any],
                      updates: dict[str, Optional[str]]) -> dict[str, Any]:
    """Nur die Geheimnisse der Vorlage; Adressen mit Signatur werden wie andere Adressen geprüft."""
    allowed = {s.key: s for s in template.secrets}
    unknown = set(updates) - set(allowed)
    if unknown:
        raise HTTPException(422, f"Unbekannte Geheimnisse: {sorted(unknown)}; erlaubt: {sorted(allowed)}")
    for key, value in updates.items():
        if value and allowed[key].is_url:
            updates = {**updates, key: _check_secret_url(value)}
    merged = _merge_secrets(template.type, current, updates)
    missing = [s.label for s in template.secrets if s.required and not merged.get(s.key)]
    if missing:
        raise HTTPException(422, {"code": "secret_missing", "message": "Es fehlt: " + ", ".join(missing)})
    return merged


def _check_secret_url(value: str) -> str:
    """Adresse als Geheimnis (z. B. Teams-Workflow mit Signatur): nur öffentliche https-Adressen."""
    value = value.strip()
    if not value.startswith("https://"):
        raise HTTPException(422, {"code": "blocked_target", "message": "Bitte eine https-Adresse angeben"})
    try:
        check_url_static(value)
    except BlockedTarget as exc:
        raise HTTPException(422, {"code": "blocked_target", "message": str(exc)}) from exc
    return value


def _merge_secrets(ctype: ConnectorType, current: dict[str, Any], updates: dict[str, Optional[str]]) -> dict[str, Any]:
    allowed = SECRET_KEYS[ctype]
    unknown = set(updates) - set(allowed)
    if unknown:
        raise HTTPException(422, f"Unbekannte Geheimnisse: {sorted(unknown)}; erlaubt: {list(allowed)}")
    if updates.get("url"):
        updates = {**updates, "url": _check_secret_url(str(updates["url"]))}
    merged = dict(current)
    for key, value in updates.items():
        if value in (None, ""):
            merged.pop(key, None)
        else:
            merged[key] = value
    return merged


@router.get("")
def list_connectors(principal: ReviewerPrincipal, session: DbSession) -> list[dict]:
    rows = session.exec(select(Connector).where(Connector.tenant_id == principal.tenant_id).order_by(Connector.name))
    return [connector_out(c) for c in rows.all()]


@router.get("/types", summary="Welche Felder und Geheimnisse ein Typ braucht")
def connector_types(principal: ReviewerPrincipal) -> dict:
    from ..connectors.http import CONFIG_MODELS

    return {
        t.value: {"config_schema": CONFIG_MODELS[t].model_json_schema(), "secrets": list(SECRET_KEYS[t])}
        for t in ConnectorType
    }


@router.get("/templates", summary="Vorlagen für verbreitete Zielsysteme")
def connector_templates(principal: ReviewerPrincipal) -> list[dict]:
    return [t.describe() for t in catalog.CATALOG.values()]


@router.post("/from-template", status_code=201, summary="Zielsystem aus einer Vorlage anlegen")
def create_from_template(body: TemplateCreate, principal: AdminPrincipal, session: DbSession) -> dict:
    enforce(session, principal.tenant, "max_connectors")
    template = _template(body.template)
    config = _template_config(template, body.values)
    secrets = _template_secrets(template, {}, body.secrets)
    connector = Connector(tenant_id=principal.tenant_id, name=body.name, type=template.type, config=config,
                          secrets_encrypted=encrypt_secret(secrets), active=body.active)
    session.add(connector)
    session.commit()
    session.refresh(connector)
    audit_principal(session, principal, "connector.created", target_type="connector", target_id=connector.id,
                    details={"name": connector.name, "type": connector.type.value, "template": template.id})
    return connector_out(connector)


@router.patch("/{connector_id}/template", summary="Zielsystem aus einer Vorlage ändern")
def update_from_template(connector_id: int, body: TemplateUpdate, principal: AdminPrincipal,
                         session: DbSession) -> dict:
    connector = _get(session, principal.tenant_id, connector_id)
    template = catalog.template_of(connector)
    if template is None:
        raise HTTPException(409, "Dieses Zielsystem stammt nicht aus einer Vorlage")
    if body.name is not None:
        connector.name = body.name
    if body.active is not None:
        connector.active = body.active
    if body.values is not None:
        connector.config = _template_config(template, body.values)
    if body.secrets is not None:
        connector.secrets_encrypted = encrypt_secret(
            _template_secrets(template, decrypt_secret_dict(connector.secrets_encrypted), body.secrets))
    connector.updated_at = utcnow()
    session.add(connector)
    session.commit()
    audit_principal(session, principal, "connector.updated", target_type="connector", target_id=connector.id,
                    details={"fields": sorted(body.model_dump(exclude_none=True, exclude={"secrets"})),
                             "secrets_changed": sorted((body.secrets or {}).keys()), "template": template.id})
    return connector_out(connector)


@router.post("", status_code=201)
def create_connector(body: ConnectorCreate, principal: AdminPrincipal, session: DbSession) -> dict:
    enforce(session, principal.tenant, "max_connectors")
    config = _check_config(body.type, body.config)
    secrets = _merge_secrets(body.type, {}, body.secrets)
    connector = Connector(tenant_id=principal.tenant_id, name=body.name, type=body.type, config=config,
                          secrets_encrypted=encrypt_secret(secrets))
    session.add(connector)
    session.commit()
    session.refresh(connector)
    audit_principal(session, principal, "connector.created", target_type="connector", target_id=connector.id,
                    details={"name": connector.name, "type": connector.type.value})
    return connector_out(connector)


@router.patch("/{connector_id}")
def update_connector(connector_id: int, body: ConnectorUpdate, principal: AdminPrincipal, session: DbSession) -> dict:
    connector = _get(session, principal.tenant_id, connector_id)
    if body.name is not None:
        connector.name = body.name
    if body.active is not None:
        connector.active = body.active
    if body.config is not None:
        connector.config = _check_config(connector.type, body.config)
    if body.secrets is not None:
        merged = _merge_secrets(connector.type, decrypt_secret_dict(connector.secrets_encrypted), body.secrets)
        connector.secrets_encrypted = encrypt_secret(merged)
    connector.updated_at = utcnow()
    session.add(connector)
    session.commit()
    audit_principal(session, principal, "connector.updated", target_type="connector", target_id=connector.id,
                    details={"fields": sorted(body.model_dump(exclude_none=True, exclude={"secrets"})),
                             "secrets_changed": sorted((body.secrets or {}).keys())})
    return connector_out(connector)


@router.post("/{connector_id}/test", summary="Probe-Payload senden")
async def test_connector(connector_id: int, body: ConnectorTest, principal: AdminPrincipal, session: DbSession) -> dict:
    connector = _get(session, principal.tenant_id, connector_id)
    ratelimit.hit("connector-test", f"tenant:{principal.tenant_id}", 20)
    key = f"ilab-test-{connector.id}-{int(utcnow().timestamp())}"
    try:
        payload = body.payload
        if catalog.template_of(connector) is not None:  # Vorlage: Testvorgang im Format des Zielsystems
            payload = catalog.request_for(connector, catalog.sample_context())
        result = await deliver(connector, payload, key, job=catalog.job_meta(catalog.sample_context()))
    except DeliveryError as exc:
        outcome = {"ok": False, "error": str(exc), "status_code": exc.status_code, "body": exc.body}
    except Exception as exc:  # noqa: BLE001
        outcome = {"ok": False, "error": f"Test fehlgeschlagen ({exc.__class__.__name__})"}
    else:
        outcome = {"ok": True, "status_code": result.status_code, "body": result.body, "reference": result.reference}
    audit_principal(session, principal, "connector.tested", target_type="connector", target_id=connector.id,
                    details={"ok": outcome["ok"], "status_code": outcome.get("status_code")})
    return outcome


@router.post("/{connector_id}/check", summary="Verbindung testen")
async def check_connector(connector_id: int, principal: AdminPrincipal, session: DbSession) -> dict:
    """Mit Prüfadresse (z. B. Zammad /api/v1/users/me): nur Anmeldung prüfen, nichts anlegen. Ohne Prüfadresse
    (Teams, n8n, Make): einen Testvorgang senden. Antworten des Zielsystems werden nicht zurückgegeben."""
    connector = _get(session, principal.tenant_id, connector_id)
    ratelimit.hit("connector-test", f"tenant:{principal.tenant_id}", 20)
    has_check = bool((connector.config or {}).get("check_url"))
    try:
        if has_check:
            result = await check_connection(connector)
        else:
            payload = catalog.request_for(connector, catalog.sample_context())
            result = await deliver(connector, payload, f"ilab-check-{connector.id}-{int(utcnow().timestamp())}",
                                   job=catalog.job_meta(catalog.sample_context()))
    except DeliveryError as exc:
        outcome = {"ok": False, "error": str(exc), "status_code": exc.status_code, "retry_after": exc.retry_after}
    except Exception as exc:  # noqa: BLE001
        outcome = {"ok": False, "error": f"Test fehlgeschlagen ({exc.__class__.__name__})"}
    else:
        outcome = {"ok": True, "status_code": result.status_code,
                   "message": "Anmeldung erfolgreich" if has_check else "Testvorgang gesendet"}
    outcome["mode"] = "check" if has_check else "send"
    audit_principal(session, principal, "connector.checked", target_type="connector", target_id=connector.id,
                    details={"ok": outcome["ok"], "status_code": outcome.get("status_code"), "mode": outcome["mode"]})
    return outcome
