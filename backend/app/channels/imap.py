"""IMAP: neue Nachrichten lesen (nur EXAMINE und BODY.PEEK), Entwürfe und Kopien ablegen (APPEND)."""
from __future__ import annotations

import base64
import imaplib
import logging
import re
import time
from collections.abc import Callable, Iterator
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from email.policy import SMTP as SMTP_POLICY
from typing import Any, Literal

from .base import ChannelError, Cursor, FetchLimits, InboundItem, ServerConfig
from .connect import open_imap, tls_info

logger = logging.getLogger(__name__)

IMAP_FAILED = "Verbindung oder Anmeldung am IMAP-Server fehlgeschlagen"
# BlockedTarget (net_guard) ist ein ValueError; ssl- und smtplib-Fehler sind OSError
IMAP_ERRORS = (imaplib.IMAP4.error, OSError, ValueError, EOFError)

# Rückfallnamen, wenn der Server keine SPECIAL-USE-Kennzeichen liefert
FOLDER_FALLBACKS = {
    "drafts": ("Drafts", "Entwürfe", "INBOX.Drafts", "INBOX/Drafts", "Draft"),
    "sent": ("Sent", "Gesendet", "Gesendete Elemente", "Sent Items", "Sent Messages", "INBOX.Sent", "INBOX/Sent"),
}
SPECIAL_USE = {"drafts": "\\drafts", "sent": "\\sent"}
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_LIST_LINE = re.compile(r'^\((?P<flags>[^)]*)\)\s+(?P<delim>"(?:[^"\\]|\\.)*"|NIL)\s+(?P<name>.+)$', re.IGNORECASE)
_SIZE = re.compile(rb"UID\s+(\d+).*?RFC822\.SIZE\s+(\d+)|RFC822\.SIZE\s+(\d+).*?UID\s+(\d+)", re.IGNORECASE)


# Ordnernamen: IMAP nutzt modifiziertes UTF-7 (RFC 3501, 5.1.3) --------------------------------
def encode_folder(name: str) -> str:
    out, buffer = [], []

    def flush() -> None:
        if buffer:
            raw = "".join(buffer).encode("utf-16-be")
            out.append("&" + base64.b64encode(raw).decode("ascii").rstrip("=").replace("/", ",") + "-")
            buffer.clear()

    for char in name:
        if 0x20 <= ord(char) <= 0x7E:
            flush()
            out.append("&-" if char == "&" else char)
        else:
            buffer.append(char)
    flush()
    return "".join(out)


def decode_folder(name: str) -> str:
    def replace(match: re.Match) -> str:
        chunk = match.group(1)
        if not chunk:
            return "&"
        data = chunk.replace(",", "/")
        data += "=" * (-len(data) % 4)
        try:
            return base64.b64decode(data).decode("utf-16-be")
        except (ValueError, UnicodeDecodeError):
            return match.group(0)

    return re.sub(r"&([A-Za-z0-9+,]*)-", replace, name)


def quote(name: str) -> str:
    """Ordnername als quoted string für Befehle (imaplib quotet selbst nicht)."""
    return '"' + encode_folder(name).replace("\\", "\\\\").replace('"', '\\"') + '"'


def _unquote(value: str) -> str:
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] == '"':
        value = re.sub(r"\\(.)", r"\1", value[1:-1])
    return value


def parse_list(lines: list[Any]) -> list[tuple[str, set[str]]]:
    """LIST-Antwort -> [(Ordnername, {kennzeichen in Kleinbuchstaben})]."""
    folders = []
    for item in lines or []:
        if isinstance(item, tuple):  # Name als Literal
            head = item[0].decode("utf-8", "replace") if isinstance(item[0], bytes) else str(item[0])
            name_part = item[1].decode("utf-8", "replace") if isinstance(item[1], bytes) else str(item[1])
            match = _LIST_LINE.match(re.sub(r"\{\d+\}$", '""', head.strip()))
            if match:
                folders.append((decode_folder(name_part), {f.lower() for f in match.group("flags").split()}))
            continue
        if not isinstance(item, (bytes, str)):
            continue
        text = item.decode("utf-8", "replace") if isinstance(item, bytes) else item
        match = _LIST_LINE.match(text.strip())
        if match:
            folders.append((decode_folder(_unquote(match.group("name"))),
                            {f.lower() for f in match.group("flags").split()}))
    return folders


def find_folder(folders: list[tuple[str, set[str]]], role: str, preferred: str | None = None) -> str | None:
    """SPECIAL-USE zuerst, dann der eingestellte Name, dann übliche Namen (ohne Groß/Klein)."""
    selectable = [(name, flags) for name, flags in folders if "\\noselect" not in flags]
    for name, flags in selectable:
        if SPECIAL_USE[role] in flags:
            return name
    by_lower = {name.lower(): name for name, _ in selectable}
    for candidate in ((preferred,) if preferred else ()) + FOLDER_FALLBACKS[role]:
        if candidate and candidate.lower() in by_lower:
            return by_lower[candidate.lower()]
    return None


def imap_date(day: datetime) -> str:
    return f"{day.day:02d}-{_MONTHS[day.month - 1]}-{day.year}"


def _int_response(imap: Any, code: str) -> int | None:
    try:
        _, data = imap.response(code)
    except IMAP_ERRORS:
        return None
    for value in data or []:
        if value is None:
            continue
        text = value.decode("ascii", "ignore") if isinstance(value, bytes) else str(value)
        if text.strip().isdigit():
            return int(text.strip())
    return None


def _search(imap: Any, *criteria: str) -> list[int]:
    status, data = imap.uid("SEARCH", None, *criteria)
    if status != "OK":
        raise ChannelError("Suche im Ordner fehlgeschlagen", kind="folder")
    return sorted({int(x) for x in b" ".join(d for d in (data or []) if isinstance(d, bytes)).split() if x.isdigit()})


def _sizes(imap: Any, uids: list[int]) -> dict[int, int]:
    if not uids:
        return {}
    status, data = imap.uid("FETCH", ",".join(str(u) for u in uids), "(UID RFC822.SIZE)")
    sizes: dict[int, int] = {}
    if status != "OK":
        return sizes
    for item in data or []:
        line = item[0] if isinstance(item, tuple) else item
        if not isinstance(line, bytes):
            continue
        match = _SIZE.search(line)
        if match:
            uid, size = (match.group(1), match.group(2)) if match.group(1) else (match.group(4), match.group(3))
            sizes[int(uid)] = int(size)
    return sizes


def _body(imap: Any, uid: int) -> bytes | None:
    status, data = imap.uid("FETCH", str(uid), "(BODY.PEEK[])")  # PEEK: setzt kein \\Seen
    if status != "OK":
        return None
    for item in data or []:
        if isinstance(item, tuple) and len(item) >= 2 and isinstance(item[1], bytes):
            return item[1]
    return None


class ImapSource:
    """Liest neue Nachrichten eines Ordners. Ändert nichts: EXAMINE, BODY.PEEK, keine Flags.

    Cursor: {"uidvalidity": int, "last_uid": int}. Erster Abruf oder neue UIDVALIDITY: nur
    Nachrichten der letzten initial_days Tage (Duplikate verhindert die Message-ID je Postfach).
    """

    kind = "imap"

    def __init__(self, config: ServerConfig, folder: str = "INBOX",
                 connect: Callable[[ServerConfig], Any] | None = None) -> None:
        self.config = config
        self.folder = folder or "INBOX"
        self._connect = connect or open_imap
        self.last_tls: dict[str, str] | None = None

    def _open(self) -> Any:
        imap = self._connect(self.config)
        self.last_tls = tls_info(imap)
        try:
            imap.login(self.config.username, self.config.password)
        except imaplib.IMAP4.error as exc:
            _close(imap)
            # Anmeldung abgelehnt: eigene Art, damit wiederholte Fehlversuche zählen (Sperre gegen Durchprobieren)
            raise ChannelError(IMAP_FAILED, kind="auth") from exc
        except BaseException:
            _close(imap)
            raise
        return imap

    def _examine(self, imap: Any) -> int:
        status, data = imap.select(quote(self.folder), readonly=True)  # EXAMINE
        if status != "OK":
            raise ChannelError(f"Ordner '{self.folder}' nicht gefunden", kind="folder")
        try:
            return int(data[0]) if data and data[0] else 0
        except (TypeError, ValueError):
            return 0

    def fetch(self, cursor: Cursor | None, limits: FetchLimits) -> Iterator[InboundItem]:
        try:
            imap = self._open()
        except IMAP_ERRORS as exc:
            raise ChannelError(IMAP_FAILED) from exc
        try:
            yield from self._fetch(imap, cursor or {}, limits)
        except ChannelError:
            raise
        except IMAP_ERRORS as exc:
            raise ChannelError(IMAP_FAILED) from exc
        finally:
            _close(imap)

    def _fetch(self, imap: Any, cursor: Cursor, limits: FetchLimits) -> Iterator[InboundItem]:
        self._examine(imap)
        uidvalidity = _int_response(imap, "UIDVALIDITY")
        uidnext = _int_response(imap, "UIDNEXT")
        resume = "last_uid" in cursor and cursor.get("uidvalidity") == uidvalidity
        if resume:
            last = int(cursor["last_uid"])
            uids = [u for u in _search(imap, "UID", f"{last + 1}:*") if u > last]
        else:
            if cursor:
                logger.info("IMAP: UIDVALIDITY hat sich geändert, Abgleich über das Zeitfenster")
            last = 0
            since = datetime.now(timezone.utc) - timedelta(days=max(limits.initial_days, 0))
            uids = _search(imap, "SINCE", imap_date(since))
        batch = uids[: max(limits.max_messages, 0)]
        sizes = _sizes(imap, batch)
        for uid in batch:
            last = max(last, uid)
            step = {"uidvalidity": uidvalidity, "last_uid": last}
            if sizes.get(uid, 0) > limits.max_bytes:
                yield InboundItem(cursor=step, ref=str(uid), skipped="too_large")
                continue
            raw = _body(imap, uid)
            if raw is None:
                yield InboundItem(cursor=step, ref=str(uid), skipped="unreadable")
            elif len(raw) > limits.max_bytes:
                yield InboundItem(cursor=step, ref=str(uid), skipped="too_large")
            else:
                yield InboundItem(cursor=step, raw=raw, ref=str(uid))
        if len(uids) <= len(batch):
            # Alles bis zur Auswahl gesehen: Cursor bis vor UIDNEXT, damit ältere Mails außerhalb
            # des Zeitfensters beim nächsten Abruf nicht nachkommen
            top = last
            if uidnext:
                top = max(top, uidnext - 1)
            elif not resume:
                top = max([top, *_search(imap, "ALL")[-1:]])
            yield InboundItem(cursor={"uidvalidity": uidvalidity, "last_uid": top})

    def check(self) -> dict[str, Any]:
        try:
            imap = self._open()
        except IMAP_ERRORS as exc:
            raise ChannelError(IMAP_FAILED) from exc
        try:
            status, lines = imap.list()
            folders = parse_list(lines) if status == "OK" else []
            messages = self._examine(imap)
        except ChannelError:
            raise
        except IMAP_ERRORS as exc:
            raise ChannelError(IMAP_FAILED) from exc
        finally:
            _close(imap)
        return {
            "ok": True,
            "tls": self.last_tls,
            "messages": messages,
            "folders": [name for name, _ in folders][:200],
            "drafts_folder": find_folder(folders, "drafts"),
            "sent_folder": find_folder(folders, "sent"),
        }


class ImapStore:
    """Legt Entwürfe oder Kopien gesendeter Antworten per APPEND ab (nur auf ausdrückliche Aktion)."""

    def __init__(self, config: ServerConfig, *, drafts_folder: str | None = None, sent_folder: str | None = None,
                 connect: Callable[[ServerConfig], Any] | None = None) -> None:
        self.config = config
        self.preferred = {"drafts": drafts_folder, "sent": sent_folder}
        self._connect = connect or open_imap

    def append(self, message: EmailMessage, role: Literal["drafts", "sent"]) -> str:
        try:
            imap = self._connect(self.config)
        except IMAP_ERRORS as exc:
            raise ChannelError(IMAP_FAILED) from exc
        try:
            imap.login(self.config.username, self.config.password)
            status, lines = imap.list()
            folder = find_folder(parse_list(lines) if status == "OK" else [], role, self.preferred[role])
            if folder is None:
                label = "Entwürfe" if role == "drafts" else "gesendete Nachrichten"
                raise ChannelError(f"Kein Ordner für {label} gefunden", kind="folder")
            flags = "(\\Draft \\Seen)" if role == "drafts" else "(\\Seen)"
            imap.allow_append = True
            try:
                status, _ = imap.append(quote(folder), flags, time.time(), message.as_bytes(policy=SMTP_POLICY))
            finally:
                imap.allow_append = False
            if status != "OK":
                raise ChannelError(f"Ablegen im Ordner '{folder}' fehlgeschlagen", kind="folder")
            return folder
        except ChannelError:
            raise
        except IMAP_ERRORS as exc:
            raise ChannelError(IMAP_FAILED) from exc
        finally:
            _close(imap)


def _close(imap: Any) -> None:
    try:
        imap.logout()
    except Exception:  # noqa: BLE001 - Abmelden ist best effort
        pass


__all__ = ["IMAP_FAILED", "ImapSource", "ImapStore", "decode_folder", "encode_folder", "find_folder",
           "imap_date", "parse_list", "quote"]
