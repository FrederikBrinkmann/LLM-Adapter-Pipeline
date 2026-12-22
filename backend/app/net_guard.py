"""Schutz vor SSRF: Kundensysteme, Webhooks und Mail-Server dürfen nicht ins interne Netz zeigen.

Vor jeder Anfrage wird der Hostname aufgelöst. Jede Adresse muss öffentlich sein; verboten sind
Loopback, private Netze, Link-Local, CGNAT (100.64.0.0/10), Multicast, reservierte und Unique-
Local-Adressen. Die Anfrage geht dann an genau die geprüfte Adresse (kein zweites Auflösen,
das per DNS-Rebinding eine andere Antwort liefern könnte). Weiterleitungen werden nicht verfolgt.
Für IMAP, POP3 und SMTP gilt dasselbe: Verbindung zur geprüften Adresse, TLS mit dem Hostnamen
(Zertifikat und SNI), siehe channels/connect.py.

LLM_PIPELINE_ALLOW_PRIVATE_TARGETS=true schaltet die Prüfung ab (nur Entwicklung und Tests).
Der eingebaute Demo-Konnektor ist nach Typ ausgenommen, nicht nach Adresse.
"""
from __future__ import annotations

import asyncio
import imaplib
import ipaddress
import re
import socket
import ssl
from dataclasses import dataclass
from urllib.parse import urlsplit, urlunsplit

from .config import settings

HOSTNAME = re.compile(r"^(?=.{1,253}$)([a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?\.)*[a-zA-Z0-9]([a-zA-Z0-9-]{0,61}[a-zA-Z0-9])?$")
_CGNAT = ipaddress.ip_network("100.64.0.0/10")


class BlockedTarget(ValueError):
    """Ziel ist nicht erlaubt (Schema, Hostname oder Adresse)."""


def address_allowed(address: str) -> bool:
    try:
        ip = ipaddress.ip_address(address.split("%", 1)[0])
    except ValueError:
        return False
    if isinstance(ip, ipaddress.IPv6Address) and ip.ipv4_mapped is not None:
        ip = ip.ipv4_mapped
    if ip.is_multicast or ip.is_loopback or ip.is_link_local or ip.is_private or ip.is_reserved:
        return False
    if ip.is_unspecified or (isinstance(ip, ipaddress.IPv4Address) and ip in _CGNAT):
        return False
    return ip.is_global


def _resolve(host: str, port: int) -> list[str]:
    try:
        infos = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError) as exc:
        raise BlockedTarget(f"Host '{host}' lässt sich nicht auflösen") from exc
    return list(dict.fromkeys(info[4][0] for info in infos))


def resolve_public(host: str, port: int) -> str:
    """Löst auf und liefert eine erlaubte Adresse; wirft BlockedTarget, sobald eine verboten ist."""
    addresses = _resolve(host, port)
    if not addresses:
        raise BlockedTarget(f"Host '{host}' lässt sich nicht auflösen")
    for address in addresses:
        if not address_allowed(address):
            raise BlockedTarget("Ziel ist eine private, lokale oder reservierte Adresse und nicht erlaubt")
    return addresses[0]


def check_hostname(host: str) -> str:
    host = (host or "").strip().rstrip(".").lower()
    if not host or (not HOSTNAME.match(host) and not _is_ip(host)):
        raise BlockedTarget("Ungültiger Hostname")
    return host


def _is_ip(value: str) -> bool:
    try:
        ipaddress.ip_address(value)
    except ValueError:
        return False
    return True


def check_url_static(url: str) -> None:
    """Prüfung beim Speichern: Schema, Hostname, keine verbotene IP als Literal."""
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https"):
        raise BlockedTarget("Nur http- und https-Adressen sind erlaubt")
    if not parts.hostname:
        raise BlockedTarget("Adresse ohne Host")
    if parts.username or parts.password:
        raise BlockedTarget("Zugangsdaten gehören nicht in die Adresse")
    if settings.allow_private_targets:
        return
    host = check_hostname(parts.hostname)
    if host == "localhost" or host.endswith(".localhost") or host.endswith(".internal") or host.endswith(".local"):
        raise BlockedTarget("Lokale Hostnamen sind nicht erlaubt")
    if _is_ip(host) and not address_allowed(host):
        raise BlockedTarget("Ziel ist eine private, lokale oder reservierte Adresse und nicht erlaubt")


@dataclass
class PinnedTarget:
    url: str  # URL mit geprüfter IP statt Hostname
    host_header: str | None
    sni_hostname: str | None


async def pin_url(url: str) -> PinnedTarget:
    """Prüft die URL vor der Anfrage und liefert die Anfrage-URL mit fester, geprüfter IP."""
    check_url_static(url)
    if settings.allow_private_targets:
        return PinnedTarget(url, None, None)
    parts = urlsplit(url)
    host = parts.hostname or ""
    port = parts.port or (443 if parts.scheme == "https" else 80)
    address = await asyncio.to_thread(resolve_public, host, port)
    ip_host = f"[{address}]" if ":" in address else address
    netloc = f"{ip_host}:{parts.port}" if parts.port else ip_host
    host_header = parts.netloc.rsplit("@", 1)[-1]
    pinned = urlunsplit((parts.scheme, netloc, parts.path, parts.query, ""))
    return PinnedTarget(pinned, host_header, host if parts.scheme == "https" else None)


def check_mail_host(host: str, port: int) -> str | None:
    """IMAP, POP3, SMTP: nur ein Hostname (kein Schema, kein Pfad) mit öffentlicher Adresse.

    Liefert die geprüfte Adresse, mit der dann auch verbunden wird (None, wenn private Ziele erlaubt sind).
    """
    host = check_hostname(host)
    if settings.allow_private_targets:
        return None
    return resolve_public(host, port)


check_imap_host = check_mail_host


class PinnedIMAP4_SSL(imaplib.IMAP4_SSL):  # noqa: N801 - Name wie in imaplib
    """IMAP über TLS an genau die geprüfte Adresse; das Zertifikat wird weiter für den Hostnamen geprüft."""

    def __init__(self, host: str, address: str | None, port: int, *, timeout: float) -> None:
        self._pinned_address = address
        super().__init__(host, port, ssl_context=ssl.create_default_context(), timeout=timeout)

    def _create_socket(self, timeout):  # type: ignore[override]
        if self._pinned_address is None:
            return super()._create_socket(timeout)
        sock = socket.create_connection((self._pinned_address, self.port), timeout)
        return self.ssl_context.wrap_socket(sock, server_hostname=self.host)


def open_imap(host: str, port: int, timeout: float) -> PinnedIMAP4_SSL:
    """Prüft das Ziel und verbindet mit der geprüften Adresse (kein zweites Auflösen, kein DNS-Rebinding)."""
    address = check_imap_host(host, port)
    return PinnedIMAP4_SSL(check_hostname(host), address, port, timeout=timeout)


__all__ = ["BlockedTarget", "PinnedIMAP4_SSL", "PinnedTarget", "address_allowed", "check_hostname",
           "check_imap_host", "check_mail_host", "check_url_static", "open_imap", "pin_url", "resolve_public"]
