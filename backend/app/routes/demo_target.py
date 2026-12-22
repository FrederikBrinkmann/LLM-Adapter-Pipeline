"""Demo-Zielsystem über das Backend.

Das Demo-Zielsystem (ticket_service) ist nie öffentlich erreichbar. Die Oberfläche unter /ziel/
fragt hier an; das Backend prüft die Anmeldung und die Mitgliedschaft im Mandanten und reicht die
Anfrage mit DEMO_TARGET_TOKEN und dem Namensraum des Mandanten weiter. Wer nicht angemeldet ist,
sieht nichts; ein Mitglied nur die Datensätze seiner Mandanten, ein Superadmin alle.
"""
from __future__ import annotations

import re
from typing import Any, Optional

import httpx
from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

from ..audit import audit_principal
from ..config import settings
from ..db import Role, Tenant
from ..deps import CurrentPrincipal, DbSession, Principal, resolve_tenant
from ..services.tenants import demo_namespace

router = APIRouter(prefix="/demo-target", tags=["demo target"])
COLLECTION = re.compile(r"^[a-z][a-z0-9_]{1,40}$")


def _collection(name: str) -> str:
    if not COLLECTION.match(name):
        raise HTTPException(404, "Sammlung nicht gefunden")
    return name


class RecordUpdate(BaseModel):
    status: Optional[str] = Field(default=None, max_length=40)
    note: Optional[str] = Field(default=None, max_length=2000)


def _tenant(session, principal: Principal, slug: str) -> tuple[Tenant, Role | None]:
    if principal.user is None:
        raise HTTPException(403, "Nur für angemeldete Benutzer")
    tenant, role = resolve_tenant(session, principal.user, slug)
    if tenant is None:
        raise HTTPException(403, {"code": "tenant_forbidden", "message": "Kein Zugriff auf diesen Mandanten"})
    return tenant, Role.SUPERADMIN if principal.user.is_superadmin else role


async def _forward(method: str, path: str, params: dict[str, Any], json: Any = None) -> Any:
    headers = {"Accept": "application/json"}
    if settings.demo_target_token:
        headers["Authorization"] = f"Bearer {settings.demo_target_token}"
    url = settings.demo_target_base_url.rstrip("/") + path
    try:
        async with httpx.AsyncClient(timeout=10, follow_redirects=False) as client:
            response = await client.request(method, url, params=params, json=json, headers=headers)
    except httpx.HTTPError as exc:
        raise HTTPException(502, "Demo-Zielsystem nicht erreichbar") from exc
    if response.status_code == 404:
        raise HTTPException(404, "Datensatz nicht gefunden")
    if response.status_code == 422:
        raise HTTPException(422, "Ungültige Angabe")
    if response.status_code >= 400:
        raise HTTPException(502, "Demo-Zielsystem hat die Anfrage abgelehnt")
    return response.json()


def _public(record: dict[str, Any], slug: str) -> dict[str, Any]:
    """Namensraum und Idempotenzschlüssel bleiben intern; nach außen zählt das Mandanten-Kürzel."""
    out = {k: v for k, v in record.items() if k not in ("idempotency_key",)}
    out["tenant"] = slug
    return out


@router.get("/collections")
async def collections(principal: CurrentPrincipal, session: DbSession, tenant: str = Query(max_length=60)) -> Any:
    t, _ = _tenant(session, principal, tenant)
    return await _forward("GET", "/collections", {"tenant": demo_namespace(session, t)})


@router.get("/collections/{collection}/records", summary="Neueste Datensätze einer Sammlung, seitenweise")
async def records(collection: str, principal: CurrentPrincipal, session: DbSession,
                  tenant: str = Query(max_length=60), limit: int = Query(default=50, ge=1, le=100),
                  offset: int = Query(default=0, ge=0, le=100_000)) -> Any:
    t, _ = _tenant(session, principal, tenant)
    _collection(collection)
    rows = await _forward("GET", f"/collections/{collection}/records",
                          {"tenant": demo_namespace(session, t), "limit": limit, "offset": offset})
    return [_public(r, t.slug) for r in rows]


@router.patch("/collections/{collection}/records/{record_id}")
async def update_record(collection: str, record_id: int, body: RecordUpdate, principal: CurrentPrincipal,
                        session: DbSession, tenant: str = Query(max_length=60)) -> Any:
    t, _ = _tenant(session, principal, tenant)
    _collection(collection)
    row = await _forward("PATCH", f"/collections/{collection}/records/{record_id}",
                         {"tenant": demo_namespace(session, t)}, json=body.model_dump(exclude_none=True))
    return _public(row, t.slug)


@router.delete("/records", summary="Alle Datensätze des Mandanten im Demo-Zielsystem löschen (Admin)")
async def clear(principal: CurrentPrincipal, session: DbSession, tenant: str = Query(max_length=60)) -> Any:
    t, role = _tenant(session, principal, tenant)
    if role not in (Role.ADMIN, Role.SUPERADMIN):
        raise HTTPException(403, "Keine Berechtigung")
    result = await _forward("DELETE", "/records", {"tenant": demo_namespace(session, t)})
    audit_principal(session, principal, "demo_target.cleared", tenant_id=t.id, target_type="tenant", target_id=t.id)
    return result
