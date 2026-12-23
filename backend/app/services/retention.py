"""Aufbewahrungsfristen. Der Worker ruft run_retention regelmäßig auf.

- Vorgänge (mit Mailtext, Auslesung, Zustellungen, Korrekturen): nach LLM_PIPELINE_RETENTION_JOB_DAYS (30)
- Protokolleinträge: nach LLM_PIPELINE_RETENTION_AUDIT_DAYS (180)
- Sandboxen, in denen sich seit LLM_PIPELINE_RETENTION_SANDBOX_INACTIVE_DAYS (90) kein Mitglied
  angemeldet hat, mit allen Daten; von Superadmins angelegte Mandanten sind keine Sandboxen und bleiben
- Kunden-Benutzer ohne Mandant, die sich ebenso lange nicht angemeldet haben
- abgelaufene Einladungen
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, field
from datetime import datetime, timedelta

from sqlalchemy import delete, func
from sqlmodel import Session, select

from ..config import settings
from ..db import (
    AuditLog,
    Correction,
    Delivery,
    Invite,
    Job,
    MailConnectionAttempt,
    Membership,
    Tenant,
    User,
    as_utc,
    utcnow,
)
from .tenants import clear_demo_records, delete_tenant, delete_user_record

logger = logging.getLogger(__name__)


@dataclass
class RetentionResult:
    jobs: int = 0
    audit_entries: int = 0
    sandboxes: int = 0
    users: int = 0
    invites: int = 0
    namespaces: list[str] = field(default_factory=list)

    def counts(self) -> dict[str, int]:
        data = asdict(self)
        data.pop("namespaces")
        return data


def _delete_old_jobs(session: Session, cutoff: datetime) -> int:
    old_jobs = select(Job.id).where(Job.created_at < cutoff)
    count = session.exec(select(func.count()).select_from(Job).where(Job.created_at < cutoff)).one()
    if count:
        session.exec(delete(Correction).where(Correction.job_id.in_(old_jobs)))  # type: ignore[call-overload]
        session.exec(delete(Delivery).where(Delivery.job_id.in_(old_jobs)))  # type: ignore[call-overload]
        session.exec(delete(Job).where(Job.created_at < cutoff))  # type: ignore[call-overload]
    return count


def _inactive_sandboxes(session: Session, cutoff: datetime) -> list[Tenant]:
    result = []
    for tenant in session.exec(select(Tenant).where(Tenant.is_sandbox == True)).all():  # noqa: E712
        logins = session.exec(
            select(User.last_login_at).where(Membership.tenant_id == tenant.id, Membership.user_id == User.id)
        ).all()
        latest = max((as_utc(v) for v in logins if v is not None), default=None)
        reference = latest or as_utc(tenant.created_at)
        if reference < cutoff:
            result.append(tenant)
    return result


def _stale_customers(session: Session, cutoff: datetime) -> list[User]:
    members = select(Membership.user_id)
    users = session.exec(
        select(User).where(User.issuer != None, User.is_superadmin == False, User.id.not_in(members))  # noqa: E711,E712
    ).all()
    return [u for u in users if as_utc(u.last_login_at or u.created_at) < cutoff]


def run_retention(session: Session, now: datetime | None = None, *, clear_target: bool = True) -> RetentionResult:
    now = now or utcnow()
    result = RetentionResult()
    result.jobs = _delete_old_jobs(session, now - timedelta(days=settings.retention_job_days))

    audit_cutoff = now - timedelta(days=settings.retention_audit_days)
    result.audit_entries = session.exec(
        select(func.count()).select_from(AuditLog).where(AuditLog.created_at < audit_cutoff)
    ).one()
    session.exec(delete(AuditLog).where(AuditLog.created_at < audit_cutoff))  # type: ignore[call-overload]

    result.invites = session.exec(select(func.count()).select_from(Invite).where(Invite.expires_at < now)).one()
    session.exec(delete(Invite).where(Invite.expires_at < now))  # type: ignore[call-overload]
    # Zähler für die Grenzen bei Verbindungstests: nach zwei Tagen ohne Bedeutung
    session.exec(delete(MailConnectionAttempt).where(  # type: ignore[call-overload]
        MailConnectionAttempt.created_at < now - timedelta(days=2)))
    session.commit()

    inactive_cutoff = now - timedelta(days=settings.retention_sandbox_inactive_days)
    for tenant in _inactive_sandboxes(session, inactive_cutoff):
        namespace = delete_tenant(session, tenant)
        result.sandboxes += 1
        if namespace:
            result.namespaces.append(namespace)
    for user in _stale_customers(session, inactive_cutoff):
        delete_user_record(session, user)
        result.users += 1
    session.commit()

    if clear_target:
        clear_demo_records(result.namespaces)
    if any(result.counts().values()):
        logger.info("Aufbewahrung: %s", result.counts())
    return result


__all__ = ["RetentionResult", "run_retention"]
