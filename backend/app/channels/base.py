"""Gemeinsame Bausteine der Kanäle: Zugangsdaten, Grenzen, Nachrichten und Fehler.

Ein Kanal besteht aus einer Quelle (holt neue Nachrichten ab einem gespeicherten Cursor) und
optional einem Sender (verschickt Antworten, legt Entwürfe oder Kopien ab). Der Cursor ist ein
JSON-Objekt, dessen Form nur die jeweilige Quelle kennt (IMAP: UIDVALIDITY und letzte UID,
POP3: gesehene UIDL, später z. B. Matrix: since-Token).
"""
from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from email.message import EmailMessage
from typing import Any, Literal, Protocol

TlsMode = Literal["ssl", "starttls"]
TLS_MODES: tuple[str, ...] = ("ssl", "starttls")
Cursor = dict[str, Any]


class ChannelError(Exception):
    """Fehler mit fester, ungefährlicher Meldung: nie Servertext, Zugangsdaten oder Adressen."""

    def __init__(self, message: str, *, kind: str = "connection") -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind  # connection | auth | folder | not_allowed | config


class ReadOnlyViolation(ChannelError):
    """Ein Befehl hätte das Postfach verändert, obwohl das nicht erlaubt ist."""

    def __init__(self, command: str) -> None:
        super().__init__(f"Befehl {command} ist in diesem Modus nicht erlaubt", kind="not_allowed")
        self.command = command


@dataclass(frozen=True)
class ServerConfig:
    """Zugang zu einem Server. Das Passwort steht nie in repr() und damit in keinem Log."""

    host: str
    port: int
    tls: str
    username: str
    password: str = field(repr=False)
    timeout: float = 30.0
    # Nur TLS 1.3 aushandeln (Option je Postfach); sonst mindestens TLS 1.2
    tls13_only: bool = False

    def __post_init__(self) -> None:
        if self.tls not in TLS_MODES:
            raise ChannelError("Unverschlüsselte Verbindungen sind nicht erlaubt (TLS: ssl oder starttls)",
                               kind="config")


@dataclass(frozen=True)
class FetchLimits:
    initial_days: int = 7  # erster Abruf (und nach UIDVALIDITY-Wechsel): nur Nachrichten dieser Tage
    max_messages: int = 50  # je Abruf
    max_bytes: int = 10_000_000  # größere Nachrichten werden übersprungen


@dataclass
class InboundItem:
    """Ein Schritt beim Abholen. cursor gilt, sobald dieser Schritt verarbeitet ist.

    raw ist None, wenn nur der Cursor weiterrückt (übersprungen oder Abschluss des Abrufs).
    """

    cursor: Cursor
    raw: bytes | None = None
    ref: str = ""  # UID bzw. UIDL, nur für Logs
    skipped: str | None = None  # too_large | unreadable


class Source(Protocol):
    kind: str

    def fetch(self, cursor: Cursor | None, limits: FetchLimits) -> Iterator[InboundItem]:
        """Liefert neue Nachrichten in Eingangsreihenfolge. Verändert nichts an der Quelle."""

    def check(self) -> dict[str, Any]:
        """Anmeldung prüfen, nur lesend. Liefert {"ok": True, ...}; Fehler als ChannelError."""


class Sender(Protocol):
    kind: str

    def send(self, message: EmailMessage, recipients: list[str]) -> None:
        """Verschickt genau an recipients (Kopfzeilen wie Cc/Bcc zählen nicht)."""

    def check(self) -> dict[str, Any]:
        """Verbindung und Anmeldung prüfen, ohne etwas zu senden."""


class Store(Protocol):
    """Ablage im Postfach des Kontos (Entwürfe, Kopien gesendeter Antworten)."""

    def append(self, message: EmailMessage, role: Literal["drafts", "sent"]) -> str:
        """Legt die Nachricht ab und liefert den Ordnernamen."""


__all__ = [
    "ChannelError",
    "Cursor",
    "FetchLimits",
    "InboundItem",
    "ReadOnlyViolation",
    "Sender",
    "ServerConfig",
    "Source",
    "Store",
    "TLS_MODES",
    "TlsMode",
]
