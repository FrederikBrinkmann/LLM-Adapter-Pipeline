"""Kanäle: Quellen, aus denen Nachrichten kommen, und Sender, über die Antworten rausgehen.

Registriert sind IMAP und POP3 als Quellen und SMTP als Sender. Ein weiterer Kanal (z. B.
Matrix oder ein Webhook-Eingang) braucht eine Klasse mit fetch()/check() bzw. send()/check()
und einen Eintrag hier; siehe docs/kanaele.md.
"""
from __future__ import annotations

from collections.abc import Callable
from typing import Any

from .base import (
    ChannelError,
    Cursor,
    FetchLimits,
    InboundItem,
    ReadOnlyViolation,
    Sender,
    ServerConfig,
    Source,
    Store,
)
from .imap import IMAP_FAILED, ImapSource, ImapStore
from .pop3 import POP3_FAILED, Pop3Source
from .smtp import SMTP_FAILED, SMTP_SEND_FAILED, SmtpSender

SOURCES: dict[str, Callable[..., Source]] = {"imap": ImapSource, "pop3": Pop3Source}
SENDERS: dict[str, Callable[..., Sender]] = {"smtp": SmtpSender}
# Fester Fehlertext je Quelle (eine Meldung für alle Verbindungs- und Anmeldefehler)
FAILED_MESSAGES = {"imap": IMAP_FAILED, "pop3": POP3_FAILED, "smtp": SMTP_FAILED}


def source_for(kind: str, *args: Any, **kwargs: Any) -> Source:
    try:
        factory = SOURCES[kind]
    except KeyError as exc:
        raise ChannelError(f"Unbekannter Eingangskanal '{kind}'", kind="config") from exc
    return factory(*args, **kwargs)


def sender_for(kind: str, *args: Any, **kwargs: Any) -> Sender:
    try:
        factory = SENDERS[kind]
    except KeyError as exc:
        raise ChannelError(f"Unbekannter Ausgangskanal '{kind}'", kind="config") from exc
    return factory(*args, **kwargs)


__all__ = [
    "FAILED_MESSAGES",
    "IMAP_FAILED",
    "POP3_FAILED",
    "SENDERS",
    "SMTP_FAILED",
    "SMTP_SEND_FAILED",
    "SOURCES",
    "ChannelError",
    "Cursor",
    "FetchLimits",
    "ImapSource",
    "ImapStore",
    "InboundItem",
    "Pop3Source",
    "ReadOnlyViolation",
    "Sender",
    "ServerConfig",
    "SmtpSender",
    "Source",
    "Store",
    "sender_for",
    "source_for",
]
