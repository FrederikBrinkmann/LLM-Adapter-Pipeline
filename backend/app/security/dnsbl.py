"""DNS-Sperrlisten (DNSBL/URIBL) für einliefernde IP und Link-Domains. Standardmäßig aus.

Wichtig für den Betrieb:
- Spamhaus und URIBL beantworten Abfragen über öffentliche Resolver (Google, Cloudflare, Quad9)
  nicht bzw. mit Fehlercodes und verlangen für kommerzielle Nutzung eine Registrierung (Spamhaus
  DQS). Mit LLM_PIPELINE_DNSBL_DQS_KEY_FILE wird die DQS-Zone <key>.zen.dq.spamhaus.net genutzt;
  der Schlüssel steht nur in der Datei und wird nie geloggt.
- Fehlercodes sind keine Treffer: 127.255.255.252/254/255 (Spamhaus: Tippfehler, öffentlicher
  Resolver, zu viele Abfragen) und 127.0.0.1 bei SURBL/URIBL (Abfrage abgelehnt). Gezählt wird nur
  127.0.0.2 bis 127.0.0.254 bzw. 127.0.1.x ff. außerhalb von 127.255.255.0/24.
"""
from __future__ import annotations

import ipaddress
import logging
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from ..config import settings
from .dns import Resolver, get_resolver

logger = logging.getLogger(__name__)
_BLOCKED_NET = ipaddress.ip_network("127.255.255.0/24")


@dataclass
class Listing:
    target: str  # IP oder Domain
    zone: str  # ohne Schlüssel
    code: str


@lru_cache(maxsize=1)
def _dqs_key() -> str | None:
    path = settings.dnsbl_dqs_key_file
    if not path:
        return None
    try:
        key = Path(path).read_text(encoding="utf-8").strip()
    except OSError:
        logger.warning("DQS-Schlüsseldatei nicht lesbar")
        return None
    return key if key.isalnum() and 10 <= len(key) <= 64 else None


def _zone(zone: str) -> str:
    """Mit DQS-Schlüssel: zen.spamhaus.org -> <key>.zen.dq.spamhaus.net."""
    key = _dqs_key()
    if key and zone.endswith(".spamhaus.org"):
        return f"{key}.{zone[: -len('.spamhaus.org')]}.dq.spamhaus.net"
    return zone


def classify(code: str) -> str:
    """listed | blocked (Fehlercode, kein Treffer) | none."""
    try:
        address = ipaddress.ip_address(code)
    except ValueError:
        return "none"
    if address.version != 4 or not str(address).startswith("127."):
        return "none"
    if address in _BLOCKED_NET or str(address) == "127.0.0.1":
        return "blocked"
    return "listed"


def _query(name: str, zone: str, resolver: Resolver) -> tuple[list[str], bool]:
    """(Treffer-Codes, Fehler/gesperrt)."""
    answer = resolver.query(f"{name}.{_zone(zone)}", "A")
    if answer is None:
        return [], True
    states = [(code, classify(code)) for code in answer.records]
    if any(state == "blocked" for _, state in states):
        logger.warning("DNS-Sperrliste %s lehnt Abfragen ab (Fehlercode); Treffer werden ignoriert", zone)
        return [], True
    return [code for code, state in states if state == "listed"], False


def check_ip(ip: str | None, resolver: Resolver | None = None) -> tuple[list[Listing], bool]:
    """(Treffer, nicht prüfbar)."""
    if not ip or not settings.dnsbl_enabled:
        return [], False
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return [], False
    if address.version == 4:
        name = ".".join(reversed(str(address).split(".")))
    else:
        name = ".".join(reversed(address.exploded.replace(":", "")))
    resolver = resolver or get_resolver()
    hits, failed = [], False
    for zone in settings.dnsbl_ip_zones:
        codes, error = _query(name, zone, resolver)
        failed |= error
        hits += [Listing(ip, zone, code) for code in codes]
    return hits, failed


def check_domains(domains: list[str], resolver: Resolver | None = None, limit: int = 10) -> tuple[list[Listing], bool]:
    if not settings.dnsbl_enabled:
        return [], False
    resolver = resolver or get_resolver()
    hits, failed = [], False
    for domain in domains[:limit]:
        for zone in settings.dnsbl_domain_zones:
            codes, error = _query(domain, zone, resolver)
            failed |= error
            hits += [Listing(domain, zone, code) for code in codes]
    return hits, failed


__all__ = ["Listing", "check_domains", "check_ip", "classify"]
