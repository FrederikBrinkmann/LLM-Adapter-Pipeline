"""Kleiner SPF-Auswerter (RFC 7208) für die Absenderprüfung.

Unterstützt: all, ip4, ip6, a, mx, include, redirect, exists (nur Existenz), ptr (gilt als kein
Treffer, wie von RFC 7208 empfohlen). Höchstens 10 DNS-Abfragen mit Mechanismen, danach permerror.
Makros werden nicht ausgewertet (Mechanismen mit "%" zählen als kein Treffer).
"""
from __future__ import annotations

import ipaddress
from dataclasses import dataclass

from .dns import Resolver

MAX_LOOKUPS = 10
QUALIFIERS = {"+": "pass", "-": "fail", "~": "softfail", "?": "neutral"}


@dataclass
class SpfResult:
    result: str  # pass | fail | softfail | neutral | none | temperror | permerror
    record: str | None = None
    all_qualifier: str | None = None  # Strenge des Eintrags: -all, ~all, ?all, +all


class _Limit(Exception):
    pass


def spf_record(domain: str, resolver: Resolver) -> tuple[str | None, bool]:
    """(Eintrag, prüfbar)."""
    answer = resolver.query(domain, "TXT")
    if answer is None:
        return None, False
    records = [r for r in answer.records if r.lower().startswith("v=spf1")]
    return (records[0] if len(records) == 1 else None), True


def strictness(record: str | None) -> str | None:
    if not record:
        return None
    for term in record.split():
        if term.lower().endswith("all") and term.lstrip("+-~?").lower() == "all":
            return (term[0] if term[0] in "+-~?" else "+") + "all"
    if "redirect=" in record.lower():
        return "redirect"
    return None


def _addresses(name: str, resolver: Resolver, counter: list[int]) -> list[str] | None:
    counter[0] += 1
    if counter[0] > MAX_LOOKUPS:
        raise _Limit
    found: list[str] = []
    for rdtype in ("A", "AAAA"):
        answer = resolver.query(name, rdtype)
        if answer is None:
            return None
        found += answer.records
    return found


def _in(ip: ipaddress._BaseAddress, addresses: list[str], prefix: int | None) -> bool:
    for value in addresses:
        try:
            net = ipaddress.ip_network(f"{value}/{prefix}" if prefix is not None else value, strict=False)
        except ValueError:
            continue
        if net.version == ip.version and ip in net:
            return True
    return False


def _check(domain: str, ip: ipaddress._BaseAddress, resolver: Resolver, counter: list[int], depth: int) -> str:
    if depth > 10:
        return "permerror"
    record, checkable = spf_record(domain, resolver)
    if not checkable:
        return "temperror"
    if record is None:
        return "none"
    redirect = None
    for term in record.split()[1:]:
        lower = term.lower()
        if lower.startswith("redirect="):
            redirect = term.split("=", 1)[1]
            continue
        if "=" in term.split(":", 1)[0]:
            continue  # unbekannte Modifikatoren
        qualifier = QUALIFIERS.get(term[0], None)
        if qualifier:
            term = term[1:]
        else:
            qualifier = "pass"
        name, _, arg = term.partition(":")
        name, _, cidr = name.partition("/")
        name = name.lower()
        if "%" in arg:
            continue
        matched = False
        if name == "all":
            matched = True
        elif name in ("ip4", "ip6"):
            matched = _in(ip, [arg], None)
        elif name == "a":
            addresses = _addresses(arg or domain, resolver, counter)
            if addresses is None:
                return "temperror"
            matched = _in(ip, addresses, int(cidr) if cidr.isdigit() else None)
        elif name == "mx":
            counter[0] += 1
            if counter[0] > MAX_LOOKUPS:
                raise _Limit
            answer = resolver.query(arg or domain, "MX")
            if answer is None:
                return "temperror"
            for mx in answer.records[:10]:
                host = mx.split()[-1].rstrip(".")
                addresses = _addresses(host, resolver, [0])
                if addresses and _in(ip, addresses, int(cidr) if cidr.isdigit() else None):
                    matched = True
                    break
        elif name == "include":
            counter[0] += 1
            if counter[0] > MAX_LOOKUPS:
                raise _Limit
            inner = _check(arg, ip, resolver, counter, depth + 1)
            if inner in ("temperror", "permerror"):
                return inner
            matched = inner == "pass"
        elif name == "exists":
            addresses = _addresses(arg, resolver, counter)
            matched = bool(addresses)
        if matched:
            return qualifier
    if redirect:
        counter[0] += 1
        if counter[0] > MAX_LOOKUPS:
            raise _Limit
        return _check(redirect, ip, resolver, counter, depth + 1)
    return "neutral"


def evaluate(domain: str, ip: str | None, resolver: Resolver) -> SpfResult:
    record, checkable = spf_record(domain, resolver)
    if not checkable:
        return SpfResult("temperror")
    if record is None:
        return SpfResult("none")
    strict = strictness(record)
    if not ip:
        return SpfResult("none", record, strict)
    try:
        address = ipaddress.ip_address(ip)
    except ValueError:
        return SpfResult("none", record, strict)
    try:
        result = _check(domain, address, resolver, [0], 0)
    except _Limit:
        result = "permerror"
    return SpfResult(result, record, strict)


__all__ = ["SpfResult", "evaluate", "spf_record", "strictness"]
