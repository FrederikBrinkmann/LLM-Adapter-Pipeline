"""Postfächer (Mail-Konten) eines Mandanten verwalten. Nur Admins; Passwörter sind nur schreibbar."""
from __future__ import annotations

import asyncio
import re
from typing import Any, Literal, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import AliasChoices, BaseModel, Field
from sqlalchemy import update
from sqlmodel import select

from .. import ratelimit
from ..audit import audit_principal
from ..channels import FAILED_MESSAGES, ChannelError
from ..config import settings
from ..db import Job, Mailbox
from ..deps import AdminPrincipal, DbSession
from ..net_guard import BlockedTarget, address_allowed, check_hostname
from ..security import encrypt_secret
from ..services import jobs as jobs_service, mail_guard, model_access
from ..services.limits import enforce
from ..services.mail import IMAP_FAILED, build_sender, build_source, record_tls
from ..services.usecases import get_use_case
from .serializers import mailbox_out

router = APIRouter(prefix="/mailboxes", tags=["mailboxes"])

Protocol = Literal["imap", "pop3"]
TlsMode = Literal["ssl", "starttls"]  # Klartext gibt es nicht
TlsMin = Literal["1.2", "1.3"]
NOT_ENABLED = "Postfächer sind für Ihren Mandanten noch nicht freigeschaltet"
AccessMode = Literal["read_only", "drafts", "send_with_approval"]
EMAIL = re.compile(r"^[^@\s<>,;\"']+@[^@\s<>,;\"']+\.[^@\s<>,;\"']+$")
# Felder, deren Änderung ein anderes Postfach bedeutet: Abgleich beginnt neu
RESYNC_FIELDS = ("protocol", "host", "username", "folder")
OPTIONAL_TEXT = ("model_id", "drafts_folder", "sent_folder", "smtp_host", "smtp_username", "from_email", "from_name")

class MailboxFields(BaseModel):
    """Gemeinsame Felder; beim Ändern ist alles optional."""

    name: Optional[str] = Field(default=None, min_length=2, max_length=100)
    protocol: Optional[Protocol] = None
    # Frühere Feldnamen imap_host/imap_port bleiben als Eingabe gültig
    host: Optional[str] = Field(default=None, max_length=253, validation_alias=AliasChoices("host", "imap_host"))
    port: Optional[int] = Field(default=None, ge=1, le=65535, validation_alias=AliasChoices("port", "imap_port"))
    tls_mode: Optional[TlsMode] = None
    tls_min_version: Optional[TlsMin] = None
    # Vertrauenswürdige Mailserver-Kennungen (authserv-id), z. B. mx.posteo.de; leer = keiner
    trusted_authserv_ids: Optional[list[str]] = Field(default=None, max_length=5)
    username: Optional[str] = Field(default=None, min_length=1, max_length=254)
    password: Optional[str] = Field(default=None, max_length=1000)
    folder: Optional[str] = Field(default=None, max_length=200)
    access_mode: Optional[AccessMode] = None
    drafts_folder: Optional[str] = Field(default=None, max_length=200)
    sent_folder: Optional[str] = Field(default=None, max_length=200)
    smtp_host: Optional[str] = Field(default=None, max_length=253)
    smtp_port: Optional[int] = Field(default=None, ge=1, le=65535)
    smtp_tls_mode: Optional[TlsMode] = None
    smtp_username: Optional[str] = Field(default=None, max_length=254)
    # None: unverändert; "": wie beim Eingang; sonst neues Passwort
    smtp_password: Optional[str] = Field(default=None, max_length=1000)
    from_email: Optional[str] = Field(default=None, max_length=254)
    from_name: Optional[str] = Field(default=None, max_length=100)
    initial_sync_days: Optional[int] = Field(default=None, ge=0, le=90)
    max_messages_per_poll: Optional[int] = Field(default=None, ge=1, le=500)
    max_message_bytes: Optional[int] = Field(default=None, ge=10_000, le=25_000_000)
    use_case_id: Optional[int] = None
    model_id: Optional[str] = Field(default=None, max_length=100)
    active: Optional[bool] = None
    poll_interval_seconds: Optional[int] = Field(default=None, ge=15, le=3600)


class MailboxCreate(MailboxFields):
    name: str = Field(min_length=2, max_length=100)
    protocol: Protocol = "imap"
    host: str = Field(max_length=253, validation_alias=AliasChoices("host", "imap_host"))
    port: int = Field(default=993, ge=1, le=65535, validation_alias=AliasChoices("port", "imap_port"))
    tls_mode: TlsMode = "ssl"
    tls_min_version: TlsMin = "1.2"
    username: str = Field(min_length=1, max_length=254)
    password: str = Field(min_length=1, max_length=1000)
    folder: str = Field(default="INBOX", max_length=200)
    access_mode: AccessMode = "read_only"
    smtp_port: int = Field(default=465, ge=1, le=65535)
    smtp_tls_mode: TlsMode = "ssl"
    initial_sync_days: int = Field(default=7, ge=0, le=90)
    max_messages_per_poll: int = Field(default=50, ge=1, le=500)
    max_message_bytes: int = Field(default=10_000_000, ge=10_000, le=25_000_000)
    use_case_id: int
    active: bool = True
    poll_interval_seconds: int = Field(default=60, ge=15, le=3600)


class MailboxUpdate(MailboxFields):
    pass


def _invalid(code: str, message: str) -> HTTPException:
    return HTTPException(422, {"code": code, "message": message})


def _require_enabled(tenant_id: int) -> None:
    """Postfächer nur für freigeschaltete Mandanten (LLM_PIPELINE_MAIL_TENANT_IDS, ["*"] = alle)."""
    if not settings.mail_allowed_for(tenant_id):
        raise HTTPException(403, {"code": "mail_not_enabled", "message": NOT_ENABLED})


VERIFY_FIRST = "Bitte zuerst Ihre E-Mail-Adresse bestätigen, dann können Sie Postfächer anbinden."


def _unverified(principal) -> bool:
    """Ohne bestätigte E-Mail-Adresse keine neuen Postfächer (Schutz bei offener Registrierung).

    Gilt für Konten aus der OIDC-Anmeldung; Passwort-Konten legt ein Admin an, API-Keys ebenso.
    """
    user = principal.user
    return bool(settings.mail_require_verified_email and user is not None and user.issuer is not None
                and not user.is_superadmin and not user.email_verified)


def _require_verified(principal) -> None:
    if _unverified(principal):
        raise HTTPException(403, {"code": "email_not_verified", "message": VERIFY_FIRST})


def _get(session, tenant_id: int, mailbox_id: int) -> Mailbox:
    mailbox = session.get(Mailbox, mailbox_id)
    if mailbox is None or mailbox.tenant_id != tenant_id:
        raise HTTPException(404, "Postfach nicht gefunden")
    return mailbox


def _host(value: str, label: str = "IMAP-Server") -> str:
    """Nur ein Hostname; lokale Namen und private Adressen nur, wenn ausdrücklich erlaubt."""
    message = f"{label}: nur ein Hostname, z. B. mail.example.org"
    try:
        host = check_hostname(value)
    except BlockedTarget as exc:
        raise _invalid("blocked_target", message) from exc
    if not settings.allow_private_targets:
        local = host == "localhost" or host.endswith((".localhost", ".local", ".internal"))
        literal = re.fullmatch(r"[0-9.]+|[0-9a-f:]+", host) is not None
        if local or (literal and not address_allowed(host)):
            raise _invalid("blocked_target", f"{label}: lokale oder private Adressen sind nicht erlaubt")
    return host


AUTHSERV = re.compile(r"[a-z0-9](?:[a-z0-9._-]{0,98}[a-z0-9])?")


def _one_line(value: str, label: str) -> str:
    if any(c in value for c in "\r\n\x00"):
        raise _invalid("invalid", f"{label} muss eine Zeile sein")
    return value.strip()


def _clean(data: dict[str, Any]) -> dict[str, Any]:
    """Normalisiert und prüft Einzelfelder (Hostnamen, Ordner, Absender, Modell)."""
    for key in OPTIONAL_TEXT:
        if key in data and isinstance(data[key], str):
            data[key] = data[key].strip() or None
    for key, label in (("name", "Name"), ("username", "Benutzername"), ("folder", "Ordner"),
                       ("drafts_folder", "Entwurfsordner"), ("sent_folder", "Gesendet-Ordner"),
                       ("smtp_username", "SMTP-Benutzer"), ("from_name", "Absendername")):
        if isinstance(data.get(key), str):
            data[key] = _one_line(data[key], label)
    if data.get("trusted_authserv_ids") is not None:
        ids = [str(v).strip().lower() for v in data["trusted_authserv_ids"] if str(v).strip()]
        if any(not AUTHSERV.fullmatch(v) for v in ids):
            raise _invalid("invalid", "Mailserver-Kennung: nur Hostname wie mx.example.org")
        data["trusted_authserv_ids"] = list(dict.fromkeys(ids))
    if data.get("host"):
        data["host"] = _host(data["host"], "Posteingangsserver")
    if data.get("smtp_host"):
        data["smtp_host"] = _host(data["smtp_host"], "SMTP-Server")
    if data.get("from_email") and not EMAIL.match(data["from_email"]):
        raise _invalid("invalid_from", "Absenderadresse ist keine gültige E-Mail-Adresse")
    return data


def _check_model(tenant, data: dict[str, Any]) -> None:
    if not data.get("model_id"):
        return
    try:
        model_access.require_default(tenant, data["model_id"])
    except KeyError as exc:
        raise _invalid("unknown_model", f"Modell '{data['model_id']}' ist nicht verfügbar") from exc
    except model_access.ModelNotAllowed as exc:
        raise HTTPException(403, {"code": "model_not_allowed", "message": str(exc)}) from exc


def _check_combination(mailbox: Mailbox, previous_mode: str | None = None) -> None:
    # Ein schon gespeicherter Modus bleibt beim Bearbeiten erhalten; wirksam ist er nur, wenn freigeschaltet
    if mailbox.access_mode not in settings.mail_access_modes and mailbox.access_mode != previous_mode:
        raise _invalid("mode_disabled", "Dieser Zugriff ist in dieser Installation nicht freigeschaltet")
    if mailbox.access_mode == "drafts" and mailbox.protocol != "imap":
        raise _invalid("drafts_need_imap", "Entwürfe im Postfach ablegen geht nur mit IMAP")
    if mailbox.access_mode == "send_with_approval" and not (mailbox.smtp_host and mailbox.from_email):
        raise _invalid("smtp_required", "Zum Senden braucht das Postfach einen SMTP-Server und eine Absenderadresse")
    if not mailbox.folder:
        mailbox.folder = "INBOX"


def _apply_passwords(mailbox: Mailbox, data: dict[str, Any]) -> None:
    password = data.pop("password", None)
    if password:
        mailbox.password_encrypted = encrypt_secret(password)
    if "smtp_password" in data:
        smtp_password = data.pop("smtp_password")
        if smtp_password is not None:
            mailbox.smtp_password_encrypted = encrypt_secret(smtp_password) if smtp_password else None


@router.get("")
def list_mailboxes(principal: AdminPrincipal, session: DbSession) -> list[dict]:
    rows = session.exec(select(Mailbox).where(Mailbox.tenant_id == principal.tenant_id).order_by(Mailbox.name))
    return [mailbox_out(m) for m in rows.all()]


@router.get("/options", summary="Was Postfächer in dieser Installation dürfen")
def mailbox_options(principal: AdminPrincipal) -> dict:
    enabled = settings.mail_allowed_for(principal.tenant_id)
    # Bestehende Postfächer bleiben nutzbar; nur neue brauchen eine bestätigte Adresse
    return {"access_modes": list(settings.mail_access_modes), "enabled": enabled,
            "message": None if enabled else NOT_ENABLED,
            "create_blocked": VERIFY_FIRST if enabled and _unverified(principal) else None}


@router.get("/{mailbox_id}")
def get_mailbox(mailbox_id: int, principal: AdminPrincipal, session: DbSession) -> dict:
    return mailbox_out(_get(session, principal.tenant_id, mailbox_id))


@router.post("", status_code=201)
def create_mailbox(body: MailboxCreate, principal: AdminPrincipal, session: DbSession) -> dict:
    _require_enabled(principal.tenant_id)
    _require_verified(principal)
    enforce(session, principal.tenant, "max_mailboxes")
    get_use_case(session, principal.tenant_id, body.use_case_id)
    data = _clean(body.model_dump())
    _check_model(principal.tenant, data)
    mailbox = Mailbox(tenant_id=principal.tenant_id, name=data["name"], host=data["host"], username=data["username"],
                      use_case_id=data["use_case_id"])
    _apply_passwords(mailbox, data)
    for key, value in data.items():
        if value is not None or key in OPTIONAL_TEXT:
            setattr(mailbox, key, value)
    _check_combination(mailbox)
    session.add(mailbox)
    session.commit()
    session.refresh(mailbox)
    audit_principal(session, principal, "mailbox.created", target_type="mailbox", target_id=mailbox.id,
                    details={"name": mailbox.name, "host": mailbox.host, "protocol": mailbox.protocol,
                             "access_mode": mailbox.access_mode})
    return mailbox_out(mailbox)


@router.patch("/{mailbox_id}")
def update_mailbox(mailbox_id: int, body: MailboxUpdate, principal: AdminPrincipal, session: DbSession) -> dict:
    _require_enabled(principal.tenant_id)
    mailbox = _get(session, principal.tenant_id, mailbox_id)
    sent = body.model_dump(exclude_unset=True)
    # null bei Pflichtfeldern heißt „unverändert“; bei optionalen Texten „leeren“
    data = _clean({k: v for k, v in sent.items() if v is not None or k in OPTIONAL_TEXT or k == "smtp_password"})
    _check_model(principal.tenant, data)
    if "use_case_id" in data:
        get_use_case(session, principal.tenant_id, data["use_case_id"])
    before = {key: getattr(mailbox, key) for key in (*RESYNC_FIELDS, "access_mode")}
    if mail_guard.paused_for_auth(mailbox) and not data.get("password"):
        if data.get("active") or any(k in data for k in ("host", "username")):
            raise _invalid("password_required", "Postfach ist pausiert: bitte das Passwort neu eingeben")
    if data.get("password"):
        resumed = mail_guard.paused_for_auth(mailbox)
        mailbox.auth_failures = 0
        if resumed:
            mailbox.active = True
            mailbox.last_error = None
    _apply_passwords(mailbox, data)
    for key, value in data.items():
        setattr(mailbox, key, value)
    _check_combination(mailbox, previous_mode=before["access_mode"])
    if any(before[key] != getattr(mailbox, key) for key in RESYNC_FIELDS):
        mailbox.sync_cursor = None  # anderes Postfach: wieder ab dem Zeitfenster
    session.add(mailbox)
    session.commit()
    session.refresh(mailbox)
    details: dict[str, Any] = {"fields": sorted(sent)}
    if before["access_mode"] != mailbox.access_mode:
        details["access_mode"] = mailbox.access_mode
    audit_principal(session, principal, "mailbox.updated", target_type="mailbox", target_id=mailbox.id, details=details)
    return mailbox_out(mailbox)


@router.delete("/{mailbox_id}", status_code=204)
def delete_mailbox(mailbox_id: int, principal: AdminPrincipal, session: DbSession,
                   delete_jobs: bool = Query(default=False, description="Vorgänge aus diesem Postfach mitlöschen")) -> None:
    mailbox = _get(session, principal.tenant_id, mailbox_id)
    deleted = 0
    if delete_jobs:
        deleted = jobs_service.delete_jobs(session, Job.tenant_id == principal.tenant_id, Job.mailbox_id == mailbox.id)
    else:
        # Vorgänge bleiben (mit ihrer Aufbewahrungsfrist), verlieren nur den Bezug zum Postfach
        session.exec(update(Job).where(Job.mailbox_id == mailbox.id).values(mailbox_id=None))  # type: ignore[call-overload]
    name = mailbox.name
    session.delete(mailbox)
    session.commit()
    audit_principal(session, principal, "mailbox.deleted", target_type="mailbox", target_id=mailbox_id,
                    details={"name": name, "jobs_deleted": deleted})


def _check(mailbox: Mailbox) -> dict:
    """Nur lesend: Anmeldung, Ordnerliste, Anzahl Nachrichten; bei Versand zusätzlich SMTP-Anmeldung.
    Liefert je Verbindung die ausgehandelte TLS-Version und den Cipher (tls, smtp.tls)."""
    failed = FAILED_MESSAGES.get(mailbox.protocol, IMAP_FAILED)
    try:
        result = build_source(mailbox).check()
    except ChannelError as exc:
        # Eine Meldung für alle Verbindungsfehler: verrät nichts darüber, welche Adressen und Ports es gibt
        return {"ok": False, "error": exc.message if exc.kind in ("folder", "config") else failed,
                "_auth_failed": exc.kind == "auth"}
    if mailbox.access_mode == "send_with_approval" and mailbox.smtp_host:
        try:
            result["smtp"] = build_sender(mailbox).check()
        except ChannelError as exc:
            result["smtp"] = {"ok": False, "error": exc.message, "_auth_failed": exc.kind == "auth"}
    return result


@router.post("/{mailbox_id}/test", summary="Verbindung testen (nur lesend)")
async def test_mailbox(mailbox_id: int, principal: AdminPrincipal, session: DbSession) -> dict:
    _require_enabled(principal.tenant_id)
    mailbox = _get(session, principal.tenant_id, mailbox_id)
    ratelimit.hit("mailbox-test", f"tenant:{principal.tenant_id}", settings.rate_limit_mailbox_tests_per_minute)
    mail_guard.check_test_allowed(session, mailbox)
    session.expunge(mailbox)  # im Thread nur lesen, keine Sitzung teilen
    result = await asyncio.to_thread(_check, mailbox)
    auth_failed = result.pop("_auth_failed", False)
    smtp_auth_failed = (result.get("smtp") or {}).pop("_auth_failed", False)
    stored = session.get(Mailbox, mailbox_id)
    mail_guard.record(session, stored, "test", auth_failed=auth_failed)
    if smtp_auth_failed and stored.smtp_host:
        mail_guard.record(session, stored, "test", auth_failed=True, host=stored.smtp_host)
    if result.get("ok"):
        record_tls(stored, "inbound", result.get("tls"))
        record_tls(stored, "smtp", (result.get("smtp") or {}).get("tls"))
        session.add(stored)
    session.commit()
    audit_principal(session, principal, "mailbox.tested", target_type="mailbox", target_id=mailbox_id,
                    details={"host": stored.host, "ok": bool(result.get("ok")), "auth_failed": auth_failed,
                             "smtp_ok": (result.get("smtp") or {}).get("ok")})
    return result
