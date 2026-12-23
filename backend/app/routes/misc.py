from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Query
from sqlmodel import select

from ..config import settings
from ..db import AuditLog
from ..deps import AdminPrincipal, DbSession, UserPrincipal
from ..llm.registry import list_models
from ..services import model_access
from .serializers import audit_out

router = APIRouter(tags=["misc"])


@router.get("/health", summary="Lebenszeichen")
def health() -> dict:
    return {"status": "ok", "version": settings.api_version}


@router.get("/models", summary="Verfügbare Sprachmodelle")
def models(principal: UserPrincipal) -> list[dict]:
    return [
        {
            "model_id": m.model_id,
            "display_name": m.display_name,
            "provider": m.provider,
            "experimental": m.config.experimental,
            # local | eu | us | cn | None (nicht angegeben); third_country: außerhalb von EU/EWR
            "data_location": m.config.data_location,
            "third_country": m.config.third_country,
            "is_default": m.model_id == settings.llm_default_model,
            # Darf der aktuelle Mandant das Modell nutzen? Externe Modelle nur mit Freigabe (services/model_access.py)
            **model_access.describe(principal.tenant, m),
        }
        for m in list_models()
    ]


@router.get("/audit", summary="Protokoll des Mandanten")
def audit_log(
    principal: AdminPrincipal,
    session: DbSession,
    action: Optional[str] = None,
    limit: int = Query(default=100, le=500),
    offset: int = 0,
) -> list[dict]:
    query = select(AuditLog)
    if principal.tenant is not None:
        query = query.where(AuditLog.tenant_id == principal.tenant.id)
    if action:
        query = query.where(AuditLog.action.startswith(action))
    rows = session.exec(query.order_by(AuditLog.id.desc()).offset(offset).limit(limit)).all()
    return [audit_out(a) for a in rows]
