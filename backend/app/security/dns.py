"""DNS-Abfragen für Absenderprüfung und Sperrlisten: kurze Zeitlimits, Zwischenspeicher, nie ein Absturz.

Abgefragt werden nur Namen, die aus der Absenderdomain (bzw. einer IP oder Link-Domain bei den
Sperrlisten) entstehen; Mail-Inhalte verlassen den Server nie. Schlägt eine Abfrage fehl
(Zeitlimit, kein Netz, SERVFAIL), liefert sie None: "nicht prüfbar". Ein leeres Ergebnis
([]) heißt dagegen: Der Name existiert nicht oder hat keinen solchen Eintrag.

Tests ersetzen den Resolver über set_resolver() durch eine Tabelle (StaticResolver).
"""
from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Protocol

from ..config import settings

logger = logging.getLogger(__name__)


@dataclass
class Answer:
    records: list[str]
    authenticated: bool = False  # AD-Bit eines prüfenden Resolvers (DNSSEC)


class Resolver(Protocol):
    def query(self, name: str, rdtype: str) -> Answer | None:
        """None: nicht prüfbar; Answer([]) : kein Eintrag."""


class SystemResolver:
    """dnspython mit dem System-Resolver oder den Adressen aus LLM_PIPELINE_DNS_RESOLVER."""

    def __init__(self, nameservers: list[str] | None = None, timeout: float = 2.0) -> None:
        import dns.flags
        import dns.resolver

        self._dns = dns
        try:
            self.resolver = dns.resolver.Resolver(configure=not nameservers)
        except Exception:  # noqa: BLE001 - ohne resolv.conf
            self.resolver = dns.resolver.Resolver(configure=False)
        if nameservers:
            self.resolver.nameservers = list(nameservers)
        self.resolver.lifetime = timeout
        self.resolver.timeout = timeout
        self.resolver.use_edns(0, dns.flags.DO, 1232)

    def query(self, name: str, rdtype: str) -> Answer | None:
        dns = self._dns
        try:
            answer = self.resolver.resolve(name, rdtype, raise_on_no_answer=False)
        except (dns.resolver.NXDOMAIN, dns.resolver.NoAnswer):
            return Answer([])
        except Exception as exc:  # noqa: BLE001 - Zeitlimit, kein Netz, SERVFAIL
            # Ohne Namen: Abfragen an Sperrlisten können einen Zugangsschlüssel enthalten
            logger.info("DNS-Abfrage (%s) nicht prüfbar (%s)", rdtype, exc.__class__.__name__)
            return None
        records = []
        for rr in answer.rrset or []:
            if rdtype == "TXT":
                records.append(b"".join(rr.strings).decode("utf-8", "replace"))
            else:
                records.append(rr.to_text())
        authenticated = bool(answer.response.flags & dns.flags.AD)
        return Answer(records, authenticated)


class DisabledResolver:
    def query(self, name: str, rdtype: str) -> Answer | None:
        return None


@dataclass
class StaticResolver:
    """Für Tests: feste Antworten je (Name, Typ); fehlende Namen gelten als nicht vorhanden."""

    records: dict[tuple[str, str], list[str]] = field(default_factory=dict)
    failing: set[str] = field(default_factory=set)  # Namen mit Zeitlimit
    authenticated: set[str] = field(default_factory=set)
    queries: list[tuple[str, str]] = field(default_factory=list)

    def query(self, name: str, rdtype: str) -> Answer | None:
        name = name.rstrip(".").lower()
        self.queries.append((name, rdtype))
        if name in self.failing:
            return None
        return Answer(list(self.records.get((name, rdtype), [])), name in self.authenticated)


class CachingResolver:
    def __init__(self, inner: Resolver, ttl: float) -> None:
        self.inner = inner
        self.ttl = ttl
        self._cache: dict[tuple[str, str], tuple[float, Answer | None]] = {}
        self._lock = threading.Lock()

    def query(self, name: str, rdtype: str) -> Answer | None:
        key = (name.rstrip(".").lower(), rdtype)
        now = time.monotonic()
        with self._lock:
            hit = self._cache.get(key)
            if hit and hit[0] > now:
                return hit[1]
        result = self.inner.query(key[0], rdtype)
        # Fehlschläge nur kurz merken, damit ein Netzproblem nicht eine Stunde nachwirkt
        expires = now + (self.ttl if result is not None else min(self.ttl, 60))
        with self._lock:
            if len(self._cache) > 50_000:
                self._cache.clear()
            self._cache[key] = (expires, result)
        return result


_resolver: Resolver | None = None


def get_resolver() -> Resolver:
    global _resolver
    if _resolver is None:
        inner: Resolver = (SystemResolver(settings.dns_resolver, settings.dns_timeout_seconds)
                           if settings.dns_enabled else DisabledResolver())
        _resolver = CachingResolver(inner, settings.dns_cache_seconds)
    return _resolver


def set_resolver(resolver: Resolver | None) -> None:
    """Tests und besondere Betriebsarten: anderen Resolver setzen (None = neu aus den Einstellungen)."""
    global _resolver
    _resolver = resolver


def txt(name: str, resolver: Resolver | None = None) -> list[str] | None:
    answer = (resolver or get_resolver()).query(name, "TXT")
    return None if answer is None else answer.records


__all__ = ["Answer", "CachingResolver", "DisabledResolver", "Resolver", "StaticResolver", "SystemResolver",
           "get_resolver", "set_resolver", "txt"]
