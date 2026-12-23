"""Received-Kette einer Mail: verbindende IP und Transportverschlüsselung je Station.

Der oberste Received-Kopf stammt vom eigenen (empfangenden) Mailserver; darunter liegende Köpfe
kann der Absender selbst geschrieben haben. Deshalb gilt die IP des ersten Hops von einer
öffentlichen Adresse als einliefernde IP (für SPF und Sperrlisten), und für TLS werden nur die
Hops von öffentlichen Adressen betrachtet ("extern").

Erkannte Formate (Beispiele in tests/test_sender_trust.py):
- Postfix:  (using TLSv1.3 with cipher TLS_AES_256_GCM_SHA384 (256/256 bits) ...) ... with ESMTPS
- Exim:     with esmtps (TLS1.3) tls TLS_AES_256_GCM_SHA384
- Microsoft 365: with Microsoft SMTP Server (version=TLS1_2, cipher=TLS_ECDHE_RSA_WITH_AES_256_GCM_SHA384)
- Gmail:    with SMTPS id ... (version=TLS1_3 cipher=TLS_AES_128_GCM_SHA256 bits=128/128)
- ohne TLS: with ESMTP / with SMTP
"""
from __future__ import annotations

import ipaddress
import re
from dataclasses import asdict, dataclass

MAX_HEADERS = 30
_IP = re.compile(r"\[(?:IPv6:)?([0-9a-fA-F:.]{3,45})\]|\(([0-9a-fA-F:]{3,45}::?[0-9a-fA-F:]*)\)|\b((?:\d{1,3}\.){3}\d{1,3})\b")
_WITH = re.compile(r"\bwith\s+(E?SMTPS?A?|LMTPS?A?|UTF8SMTPS?A?|HTTPS?|local|Microsoft SMTP Server|esmtps?a?|smtps?|lmtp)\b", re.I)
_VERSION = re.compile(
    r"(?:version=|using\s+|\(|\b)(TLS|SSL)[\s_v]?(1[._]?[0-3]|3|2)\b", re.I)
_CIPHER = re.compile(r"(?:cipher[=\s]+|\btls\s+)([A-Z0-9_-]{8,80})", re.I)
_FROM = re.compile(r"^\s*from\s+(\S+)", re.I)
_BY = re.compile(r"\bby\s+(\S+)", re.I)
_RANK = {"none": 0, "SSL3": 0, "TLS1.0": 1, "TLS1.1": 2, "unknown": 3, "TLS1.2": 3, "TLS1.3": 4}


@dataclass
class Hop:
    from_host: str | None
    ip: str | None
    by_host: str | None
    protocol: str | None
    tls: str  # none | unknown (TLS ohne Version) | TLS1.0 ... TLS1.3
    cipher: str | None
    external: bool


# Dokumentationsnetze (RFC 5737, RFC 3849) zählen als öffentlich: Beispiele und Tests nutzen sie
_DOC_NETS = tuple(ipaddress.ip_network(n) for n in ("192.0.2.0/24", "198.51.100.0/24", "203.0.113.0/24", "2001:db8::/32"))


def _public(ip: str | None) -> bool:
    if not ip:
        return False
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return False
    return address.is_global or any(address in net for net in _DOC_NETS if net.version == address.version)


def _version(text: str) -> str | None:
    match = _VERSION.search(text)
    if not match:
        return None
    kind, raw = match.group(1).upper(), match.group(2).replace("_", ".").replace("v", "")
    if kind == "SSL":
        return "SSL3"
    raw = {"10": "1.0", "11": "1.1", "12": "1.2", "13": "1.3", "1": "1.0"}.get(raw.replace(".", ""), raw)
    return f"TLS{raw}" if raw in ("1.0", "1.1", "1.2", "1.3") else None


def parse_hop(header: str) -> Hop:
    text = " ".join(str(header).split())
    head = text.split(";", 1)[0]
    from_host = (_FROM.match(head).group(1) if _FROM.match(head) else None)
    by_match = _BY.search(head)
    ip = None
    before_by = head[: by_match.start()] if by_match else head
    for match in _IP.finditer(before_by):
        candidate = next(g for g in match.groups() if g)
        try:
            ipaddress.ip_address(candidate)
        except ValueError:
            continue
        ip = candidate
        break
    with_match = _WITH.search(head)
    protocol = with_match.group(1) if with_match else None
    version = _version(text)
    cipher_match = _CIPHER.search(text)
    proto = (protocol or "").upper()
    if version:
        tls = version
    elif proto.endswith(("SMTPS", "SMTPSA", "LMTPS")) or "TLS" in text.upper().replace("TLSRPT", ""):
        tls = "unknown"
    elif proto in ("ESMTP", "SMTP", "ESMTPA", "UTF8SMTP", "UTF8SMTPA"):
        tls = "none"
    else:
        tls = "unknown" if proto.startswith("HTTPS") else "none" if proto else "unknown"
    return Hop(from_host, ip, by_match.group(1) if by_match else None, protocol, tls,
               cipher_match.group(1) if cipher_match else None, _public(ip))


def parse_chain(headers: list[str]) -> list[Hop]:
    return [parse_hop(h) for h in headers[:MAX_HEADERS]]


def connecting_ip(hops: list[Hop]) -> str | None:
    """IP, von der unser Mailserver die Mail angenommen hat (erster Hop von öffentlicher Adresse)."""
    for hop in hops:
        if hop.external:
            return hop.ip
    return None


@dataclass
class TransportSummary:
    weakest: str | None  # None = keine externen Hops erkennbar
    first_hop: dict | None
    hops: int


def transport(hops: list[Hop]) -> TransportSummary:
    external = [h for h in hops if h.external and (h.protocol or "").upper() not in ("LMTP", "LOCAL")]
    if not external:
        return TransportSummary(None, None, 0)
    weakest = min(external, key=lambda h: _RANK.get(h.tls, 3))
    first = external[0]
    return TransportSummary(weakest.tls, asdict(first) | {"external": True}, len(external))


def tls_rank(value: str | None) -> int:
    return _RANK.get(value or "unknown", 3)


__all__ = ["Hop", "TransportSummary", "connecting_ip", "parse_chain", "parse_hop", "tls_rank", "transport"]
