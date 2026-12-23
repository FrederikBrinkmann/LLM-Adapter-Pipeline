"""Verbindungen zu Mail-Servern: nur TLS, nur geprüfte Adressen, mit Zeitlimit und Befehlssperre.

- TLS immer mit ssl.create_default_context() (Zertifikat und Hostname werden geprüft), mindestens
  TLS 1.2, ohne Kompression, für TLS 1.2 nur ECDHE mit AEAD (AES-GCM, ChaCha20); je Postfach
  optional nur TLS 1.3. „starttls“ bricht ab, wenn der Server kein STARTTLS kann; Klartext gibt es nicht.
- Ausgehandelte Version und Cipher liest tls_info() aus der Verbindung (Anzeige am Postfach).
- Der Hostname wird einmal über net_guard aufgelöst und geprüft; verbunden wird mit genau dieser
  Adresse, TLS (Zertifikat, SNI) läuft weiter auf den Hostnamen.
- IMAP: Befehle, die das Postfach verändern (STORE, EXPUNGE, MOVE, COPY, DELETE, SELECT statt
  EXAMINE ...), lehnt der Client ab, bevor etwas gesendet wird. APPEND nur, wenn ausdrücklich
  freigegeben (Entwurf bzw. Kopie einer gesendeten Antwort).
- POP3: DELE wird nie gesendet.
"""
from __future__ import annotations

import imaplib
import poplib
import smtplib
import socket
import ssl

from .. import net_guard
from .base import ChannelError, ReadOnlyViolation, ServerConfig

# Verändern das Postfach oder wählen einen Ordner schreibend aus
IMAP_FORBIDDEN = frozenset({
    "SELECT", "STORE", "EXPUNGE", "MOVE", "COPY", "DELETE", "RENAME", "CREATE", "SUBSCRIBE", "UNSUBSCRIBE",
    "SETACL", "DELETEACL", "SETQUOTA", "SETANNOTATION", "SETMETADATA", "CLOSE",
})
IMAP_FORBIDDEN_UID = frozenset({"STORE", "EXPUNGE", "MOVE", "COPY"})
POP3_FORBIDDEN = frozenset({"DELE"})


TLS12_CIPHERS = "ECDHE+AESGCM:ECDHE+CHACHA20:!aNULL:!eNULL:!MD5:!SHA1:!DSS"


def tls_context(tls13_only: bool = False) -> ssl.SSLContext:
    context = ssl.create_default_context()  # prüft Zertifikat und Hostname
    context.minimum_version = ssl.TLSVersion.TLSv1_3 if tls13_only else ssl.TLSVersion.TLSv1_2
    context.options |= ssl.OP_NO_COMPRESSION
    context.set_ciphers(TLS12_CIPHERS)  # betrifft nur TLS 1.2; die Cipher von TLS 1.3 sind alle AEAD
    return context


def tls_info(connection: object) -> dict[str, str] | None:
    """Ausgehandelte TLS-Version und Cipher einer offenen Verbindung (IMAP, POP3, SMTP)."""
    sock = getattr(connection, "sock", None)
    if sock is None:
        sock = getattr(connection, "socket", None)
    if not isinstance(sock, ssl.SSLSocket):
        return None
    cipher = sock.cipher()
    version = sock.version()
    if not version:
        return None
    return {"version": version, "cipher": cipher[0] if cipher else ""}


def check_imap_command(name: str, args: tuple, allow_append: bool) -> None:
    command = str(name).upper()
    if command == "UID" and args and str(args[0]).upper() in IMAP_FORBIDDEN_UID:
        raise ReadOnlyViolation(f"UID {str(args[0]).upper()}")
    if command in IMAP_FORBIDDEN or (command == "APPEND" and not allow_append):
        raise ReadOnlyViolation(command)


def check_pop3_command(line: str | bytes) -> None:
    text = line.decode("ascii", "replace") if isinstance(line, bytes) else str(line)
    command = text.split(" ", 1)[0].strip().upper()
    if command in POP3_FORBIDDEN:
        raise ReadOnlyViolation(command)


class _ImapGuard:
    """Sperre auf Protokollebene: greift für jeden Befehl, auch für die aus imaplib selbst."""

    allow_append = False

    def _command(self, name, *args):  # type: ignore[no-untyped-def]
        check_imap_command(name, args, self.allow_append)
        return super()._command(name, *args)  # type: ignore[misc]


class GuardedIMAP4(_ImapGuard, imaplib.IMAP4):
    """Unverschlüsselter Aufbau nur als Vorstufe für STARTTLS (siehe open_imap)."""

    def __init__(self, host: str, address: str | None, port: int, *, timeout: float) -> None:
        self._pinned_address = address
        super().__init__(host, port, timeout=timeout)

    def _create_socket(self, timeout):  # type: ignore[override]
        return socket.create_connection((self._pinned_address or self.host, self.port), timeout)


class GuardedIMAP4_SSL(_ImapGuard, imaplib.IMAP4_SSL):  # noqa: N801 - Name wie in imaplib
    """IMAP über TLS an genau die geprüfte Adresse; das Zertifikat wird weiter für den Hostnamen geprüft."""

    def __init__(self, host: str, address: str | None, port: int, *, timeout: float,
                 tls13_only: bool = False) -> None:
        self._pinned_address = address
        super().__init__(host, port, ssl_context=tls_context(tls13_only), timeout=timeout)

    def _create_socket(self, timeout):  # type: ignore[override]
        sock = socket.create_connection((self._pinned_address or self.host, self.port), timeout)
        return self.ssl_context.wrap_socket(sock, server_hostname=self.host)


class GuardedPOP3(poplib.POP3):
    def __init__(self, host: str, address: str | None, port: int, *, timeout: float) -> None:
        self._pinned_address = address
        super().__init__(host, port, timeout=timeout)

    def _create_socket(self, timeout):  # type: ignore[override]
        return socket.create_connection((self._pinned_address or self.host, self.port), timeout)

    def _putcmd(self, line):  # type: ignore[override]
        check_pop3_command(line)
        return super()._putcmd(line)


class GuardedPOP3_SSL(GuardedPOP3):  # noqa: N801 - Name wie in poplib
    def __init__(self, host: str, address: str | None, port: int, *, timeout: float,
                 tls13_only: bool = False) -> None:
        self.context = tls_context(tls13_only)
        super().__init__(host, address, port, timeout=timeout)

    def _create_socket(self, timeout):  # type: ignore[override]
        return self.context.wrap_socket(super()._create_socket(timeout), server_hostname=self.host)

    def stls(self, context=None):  # type: ignore[override]
        raise poplib.error_proto("-ERR TLS läuft bereits")


class _PinnedSMTPMixin:
    _pinned_address: str | None = None

    def _get_socket(self, host, port, timeout):  # type: ignore[no-untyped-def]
        # TLS prüft weiter self._host (den Hostnamen), verbunden wird mit der geprüften Adresse
        return super()._get_socket(self._pinned_address or host, port, timeout)  # type: ignore[misc]

    def _open(self, host: str, port: int) -> None:
        code, message = self.connect(host, port)  # type: ignore[attr-defined]
        if code != 220:
            self.close()  # type: ignore[attr-defined]
            raise smtplib.SMTPConnectError(code, message)


class GuardedSMTP(_PinnedSMTPMixin, smtplib.SMTP):
    def __init__(self, host: str, address: str | None, port: int, *, timeout: float) -> None:
        self._pinned_address = address
        super().__init__(timeout=timeout)
        self._open(host, port)


class GuardedSMTP_SSL(_PinnedSMTPMixin, smtplib.SMTP_SSL):  # noqa: N801 - Name wie in smtplib
    def __init__(self, host: str, address: str | None, port: int, *, timeout: float,
                 tls13_only: bool = False) -> None:
        self._pinned_address = address
        super().__init__(timeout=timeout, context=tls_context(tls13_only))
        self._open(host, port)


def _target(config: ServerConfig) -> tuple[str, str | None]:
    host = net_guard.check_hostname(config.host)
    return host, net_guard.check_mail_host(host, config.port)


def _no_plaintext(config: ServerConfig) -> None:
    if config.tls not in ("ssl", "starttls"):
        raise ChannelError("Unverschlüsselte Verbindungen sind nicht erlaubt", kind="config")


def open_imap(config: ServerConfig) -> imaplib.IMAP4:
    _no_plaintext(config)
    host, address = _target(config)
    if config.tls == "ssl":
        return GuardedIMAP4_SSL(host, address, config.port, timeout=config.timeout, tls13_only=config.tls13_only)
    imap = GuardedIMAP4(host, address, config.port, timeout=config.timeout)
    try:
        imap.starttls(ssl_context=tls_context(config.tls13_only))  # wirft, wenn der Server kein STARTTLS kann
    except BaseException:
        imap.shutdown()
        raise
    return imap


def open_pop3(config: ServerConfig) -> poplib.POP3:
    _no_plaintext(config)
    host, address = _target(config)
    if config.tls == "ssl":
        return GuardedPOP3_SSL(host, address, config.port, timeout=config.timeout, tls13_only=config.tls13_only)
    pop = GuardedPOP3(host, address, config.port, timeout=config.timeout)
    try:
        pop.stls(tls_context(config.tls13_only))
    except BaseException:
        pop.close()
        raise
    return pop


def open_smtp(config: ServerConfig) -> smtplib.SMTP:
    _no_plaintext(config)
    host, address = _target(config)
    if config.tls == "ssl":
        return GuardedSMTP_SSL(host, address, config.port, timeout=config.timeout, tls13_only=config.tls13_only)
    smtp = GuardedSMTP(host, address, config.port, timeout=config.timeout)
    try:
        smtp.ehlo()
        smtp.starttls(context=tls_context(config.tls13_only))  # SMTPNotSupportedError ohne STARTTLS
        smtp.ehlo()
    except BaseException:
        smtp.close()
        raise
    return smtp


__all__ = [
    "GuardedIMAP4",
    "GuardedIMAP4_SSL",
    "GuardedPOP3",
    "GuardedPOP3_SSL",
    "GuardedSMTP",
    "GuardedSMTP_SSL",
    "IMAP_FORBIDDEN",
    "check_imap_command",
    "check_pop3_command",
    "open_imap",
    "open_pop3",
    "open_smtp",
    "tls_context",
    "tls_info",
]
