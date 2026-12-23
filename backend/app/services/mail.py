"""Mails aus Postfächern (IMAP oder POP3) lesen und als Vorgänge anlegen.

Das Abholen erledigen die Kanäle (backend/app/channels); hier wird geparst, begrenzt und
angelegt. Der Cursor des Postfachs rückt nach jeder verarbeiteten Nachricht weiter.
"""
from __future__ import annotations

import email
import hashlib
import logging
from contextlib import closing
from dataclasses import dataclass, field
from email.header import decode_header, make_header
from email.message import Message
from email.utils import getaddresses, parseaddr
from typing import Any

from sqlmodel import Session

from .. import monitoring
from ..audit import audit
from ..channels import (
    IMAP_FAILED,
    ChannelError,
    FetchLimits,
    ImapSource,
    ImapStore,
    Pop3Source,
    ServerConfig,
    SmtpSender,
    Source,
)
from ..config import settings
from ..db import Mailbox, Tenant, UseCase, utcnow
from ..security import decrypt_secret
from ..security.intake import MailContext
from ..security.sanitize import Sanitized, sanitize_html
from . import mail_guard
from .jobs import DuplicateMessage, create_job
from .limits import COUNTERS, limit_for

logger = logging.getLogger(__name__)
MAIL_TIMEOUT_SECONDS = 30.0
MAX_ATTACHMENTS = 50
# Kennzeichnet eine selbst gebildete Kennung für Mails ohne Message-ID (nur für Duplikate)
NO_MESSAGE_ID_DOMAIN = "ohne-message-id.invalid"
MAIL_NOT_ENABLED = "Postfächer sind für diesen Mandanten noch nicht freigeschaltet"


def record_tls(mailbox: Mailbox, role: str, info: dict[str, Any] | None) -> None:
    """Zuletzt ausgehandelte TLS-Version und Cipher am Postfach merken (inbound oder smtp)."""
    if not info:
        return
    data = dict(mailbox.tls_info or {})
    data[role] = {**info, "at": utcnow().isoformat(timespec="seconds")}
    mailbox.tls_info = data


@dataclass
class ParsedMail:
    message_id: str | None
    in_reply_to: str | None
    subject: str
    sender_email: str | None
    sender_name: str | None
    text: str
    # Nur Angaben zu Anhängen (Name, Typ, Größe); die Inhalte bleiben unberührt
    attachments: list[dict[str, Any]] = field(default_factory=list)
    # Bereinigung des HTML-Teils (nur Zählwerte) und Link-Ziele für den Spamfilter
    removed: dict[str, int] = field(default_factory=dict)
    links: list[str] = field(default_factory=list)
    hidden_text: str = field(default="", repr=False)  # nur für die Prüfung, nie gespeichert


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value))).strip()
    except (LookupError, UnicodeDecodeError, ValueError):
        return value.strip()


def strip_html(html: str) -> str:
    """Sichtbarer Text einer HTML-Mail (versteckte Inhalte entfernt, siehe security/sanitize.py)."""
    return sanitize_html(html).text


def _payload_text(part: Message) -> str:
    payload = part.get_payload(decode=True) or b""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def extract_body_info(msg: Message) -> tuple[str, Sanitized | None]:
    """Text der Mail, dazu die Bereinigung des HTML-Teils (entfernte Inhalte, Link-Ziele)."""
    if not msg.is_multipart():
        text = _payload_text(msg)
        if msg.get_content_type() == "text/html":
            clean = sanitize_html(text)
            return clean.text, clean
        return text.strip(), None
    html = None
    plain = None
    for part in msg.walk():
        if part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain" and plain is None:
            text = _payload_text(part).strip()
            if text:
                plain = text
        elif ctype == "text/html" and html is None:
            html = _payload_text(part)
    clean = sanitize_html(html) if html else None
    if plain is not None:
        # Text-Teil wird gelesen; aus dem HTML-Teil zählen nur Links und versteckte Anweisungen
        if clean is not None:
            clean = Sanitized(plain, {}, clean.links, clean.hidden_text)
        return plain, clean
    if clean is not None:
        return clean.text, clean
    return "", None


def extract_body(msg: Message) -> str:
    return extract_body_info(msg)[0]


def attachment_info(msg: Message) -> list[dict[str, Any]]:
    """Name, Typ und Größe der Anhänge. Inhalte werden nur zum Zählen der Bytes dekodiert."""
    out: list[dict[str, Any]] = []
    if not msg.is_multipart():
        return out
    for part in msg.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename()
        if part.get_content_disposition() != "attachment" and not filename:
            continue
        payload = part.get_payload(decode=True) or b""
        out.append({"name": _decode(filename)[:200] or "(ohne Namen)", "type": part.get_content_type()[:100],
                    "size": len(payload)})
        if len(out) >= MAX_ATTACHMENTS:
            break
    return out


def parse_message(raw: bytes) -> ParsedMail:
    msg = email.message_from_bytes(raw)
    name, address = parseaddr(_decode(msg.get("From")))
    reply = getaddresses([msg.get("Reply-To", "")])
    if reply and reply[0][1]:
        address = address or reply[0][1]
    text, clean = extract_body_info(msg)
    return ParsedMail(
        message_id=(msg.get("Message-ID") or "").strip() or None,
        in_reply_to=(msg.get("In-Reply-To") or "").strip() or None,
        subject=_decode(msg.get("Subject")),
        sender_email=address or None,
        sender_name=name or None,
        text=text,
        attachments=attachment_info(msg),
        removed=clean.removed if clean else {},
        links=clean.links if clean else [],
        hidden_text=clean.hidden_text if clean else "",
    )


def is_synthetic_message_id(message_id: str | None) -> bool:
    return bool(message_id) and message_id.rstrip(">").endswith("@" + NO_MESSAGE_ID_DOMAIN)


def ingest_parsed(session: Session, mailbox: Mailbox, mail: ParsedMail, raw: bytes | None = None) -> int | None:
    """Legt einen Vorgang an. Liefert die Job-ID oder None, wenn die Mail schon bekannt ist.

    Ohne Message-ID (und mit raw) entsteht eine Kennung aus dem Hash der Rohdaten, damit ein
    erneuter Abgleich (z. B. nach neuer UIDVALIDITY) keine Duplikate anlegt.
    """
    use_case = session.get(UseCase, mailbox.use_case_id)
    raw_message = raw
    if not mail.message_id and raw is not None:
        mail.message_id = f"<{hashlib.sha256(raw).hexdigest()[:40]}@{NO_MESSAGE_ID_DOMAIN}>"
    if not mail.text.strip():
        mail.text = mail.subject or "(leere Mail)"
    raw = mail.text.encode("utf-8")
    if len(raw) > settings.max_email_bytes:
        mail.text = raw[: settings.max_email_bytes].decode("utf-8", errors="ignore")
    try:
        job = create_job(
            session,
            tenant_id=mailbox.tenant_id,
            use_case=use_case,
            text=mail.text,
            model_id=mailbox.model_id or None,
            subject=mail.subject,
            sender_email=mail.sender_email,
            sender_name=mail.sender_name,
            message_id=mail.message_id,
            in_reply_to=mail.in_reply_to,
            mailbox_id=mailbox.id,
            source="mail",
            attachments=mail.attachments,
            mail=MailContext(raw=raw_message[: settings.max_email_bytes * 10] if raw_message else None,
                             removed=mail.removed, links=mail.links, hidden_text=mail.hidden_text,
                             trusted_authserv_ids=frozenset(mailbox.trusted_authserv_ids or [])),
        )
    except DuplicateMessage:
        return None
    return job.id


def _password(token: str | None) -> str:
    try:
        return decrypt_secret(token) or ""
    except RuntimeError as exc:
        raise ChannelError("Gespeicherte Zugangsdaten lassen sich nicht entschlüsseln", kind="config") from exc


def inbound_config(mailbox: Mailbox) -> ServerConfig:
    return ServerConfig(mailbox.host, mailbox.port, mailbox.tls_mode, mailbox.username,
                        _password(mailbox.password_encrypted), timeout=MAIL_TIMEOUT_SECONDS,
                        tls13_only=mailbox.tls_min_version == "1.3")


def smtp_config(mailbox: Mailbox) -> ServerConfig:
    """SMTP-Zugang; Benutzer und Passwort wie beim Eingang, wenn nicht eigens gesetzt."""
    if not mailbox.smtp_host:
        raise ChannelError("Für dieses Postfach ist kein SMTP-Server eingerichtet", kind="config")
    password = mailbox.smtp_password_encrypted or mailbox.password_encrypted
    return ServerConfig(mailbox.smtp_host, mailbox.smtp_port, mailbox.smtp_tls_mode,
                        mailbox.smtp_username or mailbox.username, _password(password), timeout=MAIL_TIMEOUT_SECONDS,
                        tls13_only=mailbox.tls_min_version == "1.3")


def build_source(mailbox: Mailbox) -> Source:
    if mailbox.protocol == "pop3":
        return Pop3Source(inbound_config(mailbox))
    if mailbox.protocol == "imap":
        return ImapSource(inbound_config(mailbox), mailbox.folder)
    raise ChannelError(f"Unbekanntes Protokoll '{mailbox.protocol}'", kind="config")


def build_store(mailbox: Mailbox) -> ImapStore | None:
    """Ablage im Postfach (Entwürfe, Gesendet) gibt es nur bei IMAP."""
    if mailbox.protocol != "imap":
        return None
    return ImapStore(inbound_config(mailbox), drafts_folder=mailbox.drafts_folder, sent_folder=mailbox.sent_folder)


def build_sender(mailbox: Mailbox) -> SmtpSender:
    if not mailbox.from_email:
        raise ChannelError("Für dieses Postfach ist keine Absenderadresse eingerichtet", kind="config")
    return SmtpSender(smtp_config(mailbox), mailbox.from_email)


def fetch_limits(mailbox: Mailbox) -> FetchLimits:
    return FetchLimits(initial_days=mailbox.initial_sync_days, max_messages=mailbox.max_messages_per_poll,
                       max_bytes=mailbox.max_message_bytes)


def _quota_left(session: Session, mailbox: Mailbox) -> bool:
    tenant = session.get(Tenant, mailbox.tenant_id)
    if tenant is None:
        return False
    return COUNTERS["max_jobs_per_day"](session, tenant) < limit_for(tenant, "max_jobs_per_day")


def _skip_unreadable(session: Session, mailbox: Mailbox, item: Any, exc: Exception) -> int:
    """Nachricht überspringen und protokollieren (ohne Inhalt); der Abruf geht mit der nächsten weiter."""
    session.rollback()
    logger.warning("Postfach %s: Nachricht %s nicht lesbar (%s), übersprungen", mailbox.id, item.ref,
                   exc.__class__.__name__)
    audit(session, "mail.unreadable", tenant_id=mailbox.tenant_id, target_type="mailbox", target_id=mailbox.id,
          details={"ref": str(item.ref)[:100], "size": len(item.raw or b""), "error": exc.__class__.__name__},
          commit=False)
    return 1


def poll_mailbox(session: Session, mailbox: Mailbox) -> int:
    """Holt neue Mails ab dem Cursor und legt Vorgänge an. Das Postfach selbst bleibt unverändert.

    Liefert die Zahl neu angelegter Vorgänge.
    """
    created = skipped = unreadable = 0
    error: str | None = None
    failed = False
    if not settings.mail_allowed_for(mailbox.tenant_id) or mail_guard.host_blocked(session, mailbox.host):
        mailbox.last_error = MAIL_NOT_ENABLED if not settings.mail_allowed_for(mailbox.tenant_id) \
            else mail_guard.HOST_BLOCKED
        mailbox.last_polled_at = utcnow()
        session.add(mailbox)
        session.commit()
        return 0
    auth_failed = False
    try:
        source = build_source(mailbox)
        with closing(source.fetch(mailbox.sync_cursor, fetch_limits(mailbox))) as items:
            for item in items:
                if item.raw is not None:
                    if not _quota_left(session, mailbox):
                        error = "Tageslimit für Vorgänge erreicht; weitere Mails folgen später"
                        break
                    job_id = None
                    try:
                        mail = parse_message(item.raw)  # auch UnicodeError/ValueError betreffen nur diese Nachricht
                    except Exception as exc:  # noqa: BLE001 - eine kaputte Nachricht darf das Postfach nicht blockieren
                        unreadable += _skip_unreadable(session, mailbox, item, exc)
                    else:
                        try:
                            job_id = ingest_parsed(session, mailbox, mail, item.raw)
                        except (KeyError, ValueError):
                            raise  # betrifft das ganze Postfach (Anwendungsfall aus, Modell fehlt): nicht weiterzählen
                        except Exception as exc:  # noqa: BLE001
                            unreadable += _skip_unreadable(session, mailbox, item, exc)
                    if job_id:
                        created += 1
                        logger.info("Postfach %s: Mail als Vorgang %s angelegt", mailbox.id, job_id)
                elif item.skipped:
                    skipped += 1
                    logger.info("Postfach %s: Nachricht %s übersprungen (%s)", mailbox.id, item.ref, item.skipped)
                mailbox.sync_cursor = item.cursor
                session.add(mailbox)
                session.commit()
        record_tls(mailbox, "inbound", getattr(source, "last_tls", None))
        if skipped and error is None:
            error = f"{skipped} Nachricht(en) übersprungen (größer als erlaubt oder nicht lesbar)"
        if unreadable and error is None:
            error = f"{unreadable} Nachricht(en) nicht lesbar und übersprungen (siehe Protokoll)"
    except ChannelError as exc:
        failed = True
        auth_failed = exc.kind == "auth"
        error = exc.message[:500]
        logger.warning("Postfach %s: %s", mailbox.id, exc.message)
    except (KeyError, ValueError) as exc:  # Use-Case deaktiviert, Modell unbekannt
        session.rollback()
        failed = True
        error = "Mail konnte nicht angelegt werden (Use-Case deaktiviert oder Modell nicht verfügbar)"
        logger.warning("Postfach %s: %s", mailbox.id, exc.__class__.__name__)
    except Exception as exc:  # noqa: BLE001 - sonst würde alle 10 s erneut abgerufen
        session.rollback()
        failed = True
        error = "Unerwarteter Fehler beim Abruf"
        logger.exception("Postfach %s: unerwarteter Fehler (%s)", mailbox.id, exc.__class__.__name__)
    mailbox.last_error = error
    mailbox.last_polled_at = utcnow()
    if mail_guard.after_poll(session, mailbox, auth_failed=auth_failed):
        logger.warning("Postfach %s pausiert nach %s fehlgeschlagenen Anmeldungen", mailbox.id, mailbox.auth_failures)
    session.add(mailbox)
    session.commit()
    monitoring.emit("worker", "mail_poll", outcome="failed" if failed else "ok",
                    protocol=mailbox.protocol if mailbox.protocol in ("imap", "pop3") else "imap", imported=created)
    return created


__all__ = ["IMAP_FAILED", "MAIL_NOT_ENABLED", "ParsedMail", "record_tls", "attachment_info", "build_sender", "build_source", "build_store",
           "extract_body", "fetch_limits", "inbound_config", "ingest_parsed", "is_synthetic_message_id",
           "parse_message", "poll_mailbox", "smtp_config", "strip_html"]
