"""Missbrauchsgrenzen je Mandant.

Die Standardwerte kommen aus der Konfiguration (LLM_PIPELINE_MAX_*). Ein Superadmin kann sie für
einzelne Mandanten über tenant.settings["limits"] anheben, etwa {"max_jobs_per_day": 1000}.
Admins eines Mandanten können diesen Schlüssel nicht selbst ändern.
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlmodel import Session, select

from ..config import settings
from ..db import (
    ApiKey,
    Connector,
    Invite,
    Job,
    Mailbox,
    Membership,
    Tenant,
    UseCase,
    utcnow,
)

LIMIT_NAMES = (
    "max_jobs_per_day",
    "max_use_cases",
    "max_connectors",
    "max_api_keys",
    "max_pending_invites",
    "max_members",
    "max_mailboxes",
)


def limit_for(tenant: Tenant | None, name: str) -> int:
    default = int(getattr(settings, name))
    if tenant is None:
        return default
    if name == "max_mailboxes" and tenant.is_sandbox:
        default = settings.max_mailboxes_sandbox
    override = (tenant.settings or {}).get("limits", {}).get(name)
    return int(override) if isinstance(override, int) and override >= 0 else default


def _count(session: Session, model, *conditions) -> int:
    return session.exec(select(func.count()).select_from(model).where(*conditions)).one()


def _pending_invites(session: Session, tenant: Tenant) -> int:
    now = utcnow()
    return _count(session, Invite, Invite.tenant_id == tenant.id, Invite.accepted_at == None,  # noqa: E711
                  Invite.revoked_at == None, Invite.expires_at > now)  # noqa: E711


COUNTERS = {
    "max_jobs_per_day": lambda s, t: _count(s, Job, Job.tenant_id == t.id, Job.created_at >= utcnow() - timedelta(days=1)),
    "max_use_cases": lambda s, t: _count(s, UseCase, UseCase.tenant_id == t.id),
    "max_connectors": lambda s, t: _count(s, Connector, Connector.tenant_id == t.id),
    "max_api_keys": lambda s, t: _count(s, ApiKey, ApiKey.tenant_id == t.id, ApiKey.revoked_at == None),  # noqa: E711
    "max_pending_invites": _pending_invites,
    "max_members": lambda s, t: _count(s, Membership, Membership.tenant_id == t.id),
    "max_mailboxes": lambda s, t: _count(s, Mailbox, Mailbox.tenant_id == t.id),
}


def usage(session: Session, tenant: Tenant) -> dict[str, int]:
    return {name: COUNTERS[name](session, tenant) for name in LIMIT_NAMES}


MESSAGES = {
    "max_jobs_per_day": "Tageslimit erreicht: höchstens {n} Vorgänge pro Mandant in 24 Stunden",
    "max_use_cases": "Limit erreicht: höchstens {n} Use-Cases pro Mandant",
    "max_connectors": "Limit erreicht: höchstens {n} Zielsysteme pro Mandant",
    "max_api_keys": "Limit erreicht: höchstens {n} aktive API-Keys pro Mandant",
    "max_pending_invites": "Limit erreicht: höchstens {n} offene Einladungen pro Mandant",
    "max_members": "Limit erreicht: höchstens {n} Mitglieder pro Mandant",
    "max_mailboxes": "Limit erreicht: höchstens {n} Postfächer pro Mandant",
}


def enforce(session: Session, tenant: Tenant, name: str, *, adding: int = 1) -> None:
    """Wirft 429 (Tageslimit) bzw. 409, wenn die Grenze mit `adding` weiteren Einträgen überschritten wäre."""
    limit = limit_for(tenant, name)
    if COUNTERS[name](session, tenant) + adding > limit:
        code = status.HTTP_429_TOO_MANY_REQUESTS if name == "max_jobs_per_day" else status.HTTP_409_CONFLICT
        raise HTTPException(code, {"code": "quota_exceeded", "limit": name, "message": MESSAGES[name].format(n=limit)})


def check_email_size(text: str) -> None:
    if len(text.encode("utf-8")) > settings.max_email_bytes:
        raise HTTPException(
            413,  # Inhalt zu groß
            {"code": "email_too_large", "message": f"Mailtext zu groß (höchstens {settings.max_email_bytes // 1000} kB)"},
        )


def limits_overview(session: Session, tenant: Tenant) -> dict[str, dict[str, int]]:
    used = usage(session, tenant)
    return {name: {"used": used[name], "limit": limit_for(tenant, name)} for name in LIMIT_NAMES}


__all__ = ["LIMIT_NAMES", "check_email_size", "enforce", "limit_for", "limits_overview", "usage"]
