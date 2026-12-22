"""Mails aus Postfächern (IMAP oder POP3) lesen und als Vorgänge anlegen.

Das Abholen erledigen die Kanäle (backend/app/channels); hier wird geparst, begrenzt und
angelegt. Der Cursor des Postfachs rückt nach jeder verarbeiteten Nachricht weiter.
"""
from __future__ import annotations

import email
import hashlib
import logging
import re
from contextlib import closing
from dataclasses import dataclass, field
from email.header import decode_header, make_header
from email.message import Message
from email.utils import getaddresses, parseaddr
from typing import Any

from sqlmodel import Session

from .. import monitoring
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
from .jobs import DuplicateMessage, create_job
from .limits import COUNTERS, limit_for

logger = logging.getLogger(__name__)
MAIL_TIMEOUT_SECONDS = 30.0
MAX_ATTACHMENTS = 50
# Kennzeichnet eine selbst gebildete Kennung für Mails ohne Message-ID (nur für Duplikate)
NO_MESSAGE_ID_DOMAIN = "ohne-message-id.invalid"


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


def _decode(value: str | None) -> str:
    if not value:
        return ""
    try:
        return str(make_header(decode_header(value))).strip()
    except (LookupError, UnicodeDecodeError, ValueError):
        return value.strip()


MAX_HTML_CHARS = 1_000_000
_BLOCK_START = re.compile(r"<(script|style)\b")


def _drop_script_style(html: str) -> str:
    """Entfernt <script>- und <style>-Blöcke in einem Durchgang (ohne Rückverweise im Muster)."""
    lower = html.lower()
    parts, pos = [], 0
    while (match := _BLOCK_START.search(lower, pos)) is not None:
        parts += [html[pos:match.start()], " "]
        end = lower.find("</" + match.group(1), match.end())
        close = lower.find(">", end) if end != -1 else -1
        pos = len(html) if close == -1 else close + 1
    parts.append(html[pos:])
    return "".join(parts)


def strip_html(html: str) -> str:
    # Fremdes HTML: begrenzte Größe, alle Muster linear (kein Ansetzen über den ganzen Rest)
    text = _drop_script_style(html[:MAX_HTML_CHARS])
    text = re.sub(r"(?i)<br\s{0,10}/?>|</p>|</div>|</li>", "\n", text)
    text = re.sub(r"<[^<>]*>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    return re.sub(r"\n\s*\n+", "\n\n", text).strip()


def _payload_text(part: Message) -> str:
    payload = part.get_payload(decode=True) or b""
    charset = part.get_content_charset() or "utf-8"
    try:
        return payload.decode(charset, errors="replace")
    except LookupError:
        return payload.decode("utf-8", errors="replace")


def extract_body(msg: Message) -> str:
    if not msg.is_multipart():
        text = _payload_text(msg)
        return strip_html(text) if msg.get_content_type() == "text/html" else text.strip()
    html = None
    for part in msg.walk():
        if part.get_content_disposition() == "attachment":
            continue
        ctype = part.get_content_type()
        if ctype == "text/plain":
            text = _payload_text(part).strip()
            if text:
                return text
        elif ctype == "text/html" and html is None:
            html = _payload_text(part)
    return strip_html(html) if html else ""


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
    return ParsedMail(
        message_id=(msg.get("Message-ID") or "").strip() or None,
        in_reply_to=(msg.get("In-Reply-To") or "").strip() or None,
        subject=_decode(msg.get("Subject")),
        sender_email=address or None,
        sender_name=name or None,
        text=extract_body(msg),
        attachments=attachment_info(msg),
    )


def is_synthetic_message_id(message_id: str | None) -> bool:
    return bool(message_id) and message_id.rstrip(">").endswith("@" + NO_MESSAGE_ID_DOMAIN)


def ingest_parsed(session: Session, mailbox: Mailbox, mail: ParsedMail, raw: bytes | None = None) -> int | None:
    """Legt einen Vorgang an. Liefert die Job-ID oder None, wenn die Mail schon bekannt ist.

    Ohne Message-ID (und mit raw) entsteht eine Kennung aus dem Hash der Rohdaten, damit ein
    erneuter Abgleich (z. B. nach neuer UIDVALIDITY) keine Duplikate anlegt.
    """
    use_case = session.get(UseCase, mailbox.use_case_id)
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
                        _password(mailbox.password_encrypted), timeout=MAIL_TIMEOUT_SECONDS)


def smtp_config(mailbox: Mailbox) -> ServerConfig:
    """SMTP-Zugang; Benutzer und Passwort wie beim Eingang, wenn nicht eigens gesetzt."""
    if not mailbox.smtp_host:
        raise ChannelError("Für dieses Postfach ist kein SMTP-Server eingerichtet", kind="config")
    password = mailbox.smtp_password_encrypted or mailbox.password_encrypted
    return ServerConfig(mailbox.smtp_host, mailbox.smtp_port, mailbox.smtp_tls_mode,
                        mailbox.smtp_username or mailbox.username, _password(password), timeout=MAIL_TIMEOUT_SECONDS)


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


def poll_mailbox(session: Session, mailbox: Mailbox) -> int:
    """Holt neue Mails ab dem Cursor und legt Vorgänge an. Das Postfach selbst bleibt unverändert.

    Liefert die Zahl neu angelegter Vorgänge.
    """
    created = skipped = 0
    error: str | None = None
    failed = False
    try:
        source = build_source(mailbox)
        with closing(source.fetch(mailbox.sync_cursor, fetch_limits(mailbox))) as items:
            for item in items:
                if item.raw is not None:
                    if not _quota_left(session, mailbox):
                        error = "Tageslimit für Vorgänge erreicht; weitere Mails folgen später"
                        break
                    mail = parse_message(item.raw)
                    job_id = ingest_parsed(session, mailbox, mail, item.raw)
                    if job_id:
                        created += 1
                        logger.info("Postfach %s: Mail als Vorgang %s angelegt", mailbox.id, job_id)
                elif item.skipped:
                    skipped += 1
                    logger.info("Postfach %s: Nachricht %s übersprungen (%s)", mailbox.id, item.ref, item.skipped)
                mailbox.sync_cursor = item.cursor
                session.add(mailbox)
                session.commit()
        if skipped and error is None:
            error = f"{skipped} Nachricht(en) übersprungen (größer als erlaubt oder nicht lesbar)"
    except ChannelError as exc:
        failed = True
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
    session.add(mailbox)
    session.commit()
    monitoring.emit("worker", "mail_poll", outcome="failed" if failed else "ok",
                    protocol=mailbox.protocol if mailbox.protocol in ("imap", "pop3") else "imap", imported=created)
    return created


__all__ = ["IMAP_FAILED", "ParsedMail", "attachment_info", "build_sender", "build_source", "build_store",
           "extract_body", "fetch_limits", "inbound_config", "ingest_parsed", "is_synthetic_message_id",
           "parse_message", "poll_mailbox", "smtp_config", "strip_html"]
