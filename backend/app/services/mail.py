"""Mails aus IMAP-Postfächern lesen und als Vorgänge anlegen."""
from __future__ import annotations

import email
import imaplib
import logging
import re
from dataclasses import dataclass
from email.header import decode_header, make_header
from email.message import Message
from email.utils import getaddresses, parseaddr

from sqlmodel import Session

from ..config import settings
from ..db import Mailbox, UseCase, utcnow
from ..net_guard import BlockedTarget, open_imap
from ..security import decrypt_secret
from .jobs import DuplicateMessage, create_job

logger = logging.getLogger(__name__)
IMAP_FAILED = "Verbindung oder Anmeldung am IMAP-Server fehlgeschlagen"


@dataclass
class ParsedMail:
    message_id: str | None
    in_reply_to: str | None
    subject: str
    sender_email: str | None
    sender_name: str | None
    text: str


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
    )


def ingest_parsed(session: Session, mailbox: Mailbox, mail: ParsedMail) -> int | None:
    """Legt einen Vorgang an. Liefert die Job-ID oder None, wenn die Mail schon bekannt ist."""
    use_case = session.get(UseCase, mailbox.use_case_id)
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
        )
    except DuplicateMessage:
        return None
    return job.id


def poll_mailbox(session: Session, mailbox: Mailbox) -> int:
    """Holt ungelesene Mails, legt Vorgänge an und markiert sie danach als gelesen."""
    password = decrypt_secret(mailbox.password_encrypted) or ""
    created = 0
    try:
        with open_imap(mailbox.imap_host, mailbox.imap_port, timeout=30) as imap:
            imap.login(mailbox.username, password)
            status, _ = imap.select(mailbox.folder)
            if status != "OK":
                raise RuntimeError(f"Ordner '{mailbox.folder}' nicht gefunden")
            status, data = imap.uid("search", None, "UNSEEN")
            if status != "OK":
                raise RuntimeError("Suche nach ungelesenen Mails fehlgeschlagen")
            for uid in (data[0] or b"").split():
                status, fetched = imap.uid("fetch", uid, "(BODY.PEEK[])")
                if status != "OK" or not fetched or not isinstance(fetched[0], tuple):
                    continue
                mail = parse_message(fetched[0][1])
                job_id = ingest_parsed(session, mailbox, mail)
                if job_id:
                    created += 1
                    logger.info("Postfach %s: Mail als Vorgang %s angelegt", mailbox.id, job_id)
                imap.uid("store", uid, "+FLAGS", "(\\Seen)")
        mailbox.last_error = None
    except BlockedTarget:
        mailbox.last_error = IMAP_FAILED
        logger.warning("Postfach %s: Ziel nicht erlaubt", mailbox.id)
    except RuntimeError as exc:  # eigene Meldungen nach erfolgreicher Anmeldung (Ordner, Suche)
        mailbox.last_error = str(exc)[:500]
        logger.warning("Postfach %s: %s", mailbox.id, exc)
    except (imaplib.IMAP4.error, OSError, ValueError) as exc:
        mailbox.last_error = IMAP_FAILED
        logger.warning("Postfach %s: %s", mailbox.id, exc.__class__.__name__)
    mailbox.last_polled_at = utcnow()
    session.add(mailbox)
    session.commit()
    return created


__all__ = ["ParsedMail", "extract_body", "ingest_parsed", "parse_message", "poll_mailbox", "strip_html"]
