"""Antwortformate der API. Geheimnisse und Passwort-Hashes verlassen den Server nie."""
from __future__ import annotations

from typing import Any

from ..config import settings
from ..security import sender_trust
from ..services import mail_guard
from ..db import (
    ApiKey,
    AuditLog,
    Connector,
    Delivery,
    Invite,
    Job,
    Mailbox,
    Membership,
    Tenant,
    UseCase,
    UseCaseVersion,
    User,
    as_utc,
    utcnow,
)
from ..security import decrypt_secret_dict


def _dt(value: Any) -> str | None:
    if not value:
        return None
    return as_utc(value).isoformat()


def tenant_out(t: Tenant) -> dict:
    return {"id": t.id, "name": t.name, "slug": t.slug, "active": t.active, "settings": t.settings,
            "is_sandbox": t.is_sandbox, "mail_enabled": settings.mail_allowed_for(t.id),
            "created_at": _dt(t.created_at)}


def login_provider(u: User) -> str:
    if u.issuer is None:
        return "password"
    return "staff" if u.issuer == settings.oidc_staff_issuer.rstrip("/") else "kunden"


def user_out(u: User) -> dict:
    return {"id": u.id, "email": u.email, "email_verified": bool(u.email_verified or u.issuer is None),
            "name": u.name, "is_superadmin": u.is_superadmin,
            "provider": login_provider(u), "active": u.active, "created_at": _dt(u.created_at),
            "last_login_at": _dt(u.last_login_at), "terms_version": u.terms_version,
            "terms_accepted_at": _dt(u.terms_accepted_at)}


def member_out(m: Membership, u: User) -> dict:
    return {"user_id": u.id, "email": u.email, "name": u.name, "role": m.role, "since": _dt(m.created_at),
            "last_login_at": _dt(u.last_login_at), "provider": login_provider(u)}


def invite_out(i: Invite) -> dict:
    now = utcnow()
    status = ("accepted" if i.accepted_at else "revoked" if i.revoked_at else
              "expired" if as_utc(i.expires_at) <= now else "pending")
    return {"id": i.id, "email": i.email, "role": i.role, "status": status, "created_at": _dt(i.created_at),
            "expires_at": _dt(i.expires_at), "accepted_at": _dt(i.accepted_at), "revoked_at": _dt(i.revoked_at)}


def api_key_out(k: ApiKey) -> dict:
    return {"id": k.id, "name": k.name, "prefix": k.prefix, "created_at": _dt(k.created_at),
            "last_used_at": _dt(k.last_used_at), "revoked_at": _dt(k.revoked_at)}


def use_case_out(u: UseCase, config: dict | None = None) -> dict:
    data = {"id": u.id, "name": u.name, "slug": u.slug, "description": u.description, "active": u.active,
            "current_version": u.current_version, "created_at": _dt(u.created_at), "updated_at": _dt(u.updated_at)}
    if config is not None:
        data["config"] = config
    return data


def version_out(v: UseCaseVersion, with_config: bool = False) -> dict:
    data = {"id": v.id, "version": v.version, "note": v.note, "created_by": v.created_by,
            "created_at": _dt(v.created_at)}
    if with_config:
        data["config"] = v.config
    return data


def connector_out(c: Connector) -> dict:
    try:
        secret_names = sorted(k for k, v in decrypt_secret_dict(c.secrets_encrypted).items() if v)
    except RuntimeError:
        secret_names = []
    return {"id": c.id, "name": c.name, "type": c.type, "config": c.config, "secrets_set": secret_names,
            "active": c.active, "created_at": _dt(c.created_at), "updated_at": _dt(c.updated_at)}


def mailbox_out(m: Mailbox) -> dict:
    """Passwörter nie, nur ob sie gesetzt sind."""
    return {"id": m.id, "name": m.name, "protocol": m.protocol, "host": m.host, "port": m.port,
            "tls_mode": m.tls_mode, "tls_min_version": m.tls_min_version,
            "trusted_authserv_ids": m.trusted_authserv_ids or [], "tls_info": m.tls_info or {},
            "username": m.username, "password_set": bool(m.password_encrypted),
            "folder": m.folder, "access_mode": m.access_mode, "drafts_folder": m.drafts_folder,
            "sent_folder": m.sent_folder, "smtp_host": m.smtp_host, "smtp_port": m.smtp_port,
            "smtp_tls_mode": m.smtp_tls_mode, "smtp_username": m.smtp_username,
            "smtp_password_set": bool(m.smtp_password_encrypted), "from_email": m.from_email,
            "from_name": m.from_name, "initial_sync_days": m.initial_sync_days,
            "max_messages_per_poll": m.max_messages_per_poll, "max_message_bytes": m.max_message_bytes,
            "synced": bool(m.sync_cursor), "use_case_id": m.use_case_id, "model_id": m.model_id,
            "active": m.active, "poll_interval_seconds": m.poll_interval_seconds,
            "last_polled_at": _dt(m.last_polled_at), "last_error": m.last_error, "created_at": _dt(m.created_at),
            "auth_failures": m.auth_failures, "paused_for_auth": mail_guard.paused_for_auth(m)}


def delivery_out(d: Delivery) -> dict:
    return {"id": d.id, "job_id": d.job_id, "connector_id": d.connector_id, "status": d.status,
            "attempts": d.attempts, "next_attempt_at": _dt(d.next_attempt_at), "response_status": d.response_status,
            "response_body": d.response_body, "external_reference": d.external_reference,
            "last_error": d.last_error, "idempotency_key": d.idempotency_key, "request_payload": d.request_payload,
            "created_at": _dt(d.created_at), "delivered_at": _dt(d.delivered_at)}


def job_summary(j: Job) -> dict:
    return {"id": j.id, "use_case_id": j.use_case_id, "use_case_version": j.use_case_version,
            "status": j.status, "source": j.source, "subject": j.subject, "sender_email": j.sender_email,
            "sender_name": j.sender_name, "category": j.category, "priority": j.priority,
            "confidence": j.confidence, "summary": (j.result_json or {}).get("summary"),
            "review_reasons": j.review_reasons, "missing_fields": j.missing_fields, "model_id": j.model_id,
            "attempts": j.attempts, "error_message": j.error_message, "created_at": _dt(j.created_at),
            "completed_at": _dt(j.completed_at), "updated_at": _dt(j.updated_at),
            "injection_suspected": j.injection_suspected, **security_summary(j.security or {})}


def security_summary(security: dict) -> dict:
    """Kurzfassung für Listen: Absender-Vertrauen und Spam-Urteil."""
    trust = security.get("sender_trust")
    spam = security.get("spam") or {}
    return {
        "sender_trust": sender_trust.badge(trust) if trust else None,
        "spam": ({"verdict": spam.get("verdict"), "score": spam.get("score"),
                  "reasons": [s.get("text") for s in spam.get("signals") or []][:5]}
                 if spam and spam.get("enabled", True) else None),
    }


def job_detail(j: Job, deliveries: list[Delivery]) -> dict:
    return {**job_summary(j), "input_text": j.input_text, "message_id": j.message_id,
            "in_reply_to": j.in_reply_to, "result": j.result_json, "payload": j.payload_json,
            "classification_confidence": j.classification_confidence, "llm_usage": j.llm_usage,
            "reviewed_by": j.reviewed_by, "reviewed_at": _dt(j.reviewed_at), "security": j.security or {},
            "deliveries": [delivery_out(d) for d in deliveries]}


def audit_out(a: AuditLog) -> dict:
    return {"id": a.id, "tenant_id": a.tenant_id, "user_id": a.user_id, "actor": a.actor, "action": a.action,
            "target_type": a.target_type, "target_id": a.target_id, "details": a.details,
            "created_at": _dt(a.created_at)}
