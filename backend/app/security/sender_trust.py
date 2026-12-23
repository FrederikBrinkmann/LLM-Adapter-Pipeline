"""Absender-Vertrauen: eigene Prüfungen der Absenderdomain, Punktzahl 0–100 und Begründung.

Eingabe ist die Rohmail (Kopfzeilen und Inhalt, so wie sie vom Mailserver kommt) und was der
Mandant schon kennt (Domains früherer Absender, eigene Domains). Abgefragt wird nur DNS für die
Absenderdomain (und die Domain im Return-Path); Inhalte verlassen den Server nie.

Getrennt gehalten:
- eigene Prüfungen: DKIM-Signaturen (dkimpy), DMARC (Richtlinie und Ausrichtung), S/MIME
  (smime.py), TLS-Kette (received.py), Ähnlichkeit der Domain, erster Kontakt;
- SPF lässt sich beim nachträglichen Lesen per IMAP nicht verlässlich nachrechnen (die
  einliefernde IP steht nur in Received-Köpfen, Weiterleitungen verfälschen sie). Gewertet wird
  SPF deshalb nur aus einem vertrauenswürdigen Authentication-Results-Kopf, sonst "nicht
  prüfbar". Die eigene Rechnung mit der IP aus dem obersten Received-Kopf steht nur als
  ungewertete Schätzung in checks["spf"]["estimate"];
- "vom Mailserver gemeldet": Authentication-Results zählen nur mit einer authserv-id, die am
  Postfach oder in LLM_PIPELINE_TRUSTED_AUTHSERV_IDS eingetragen ist. Standard: keiner, denn
  solche Köpfe kann jeder Absender selbst mitschicken.

Gewichte (Punkte, Start bei 50; siehe docs/sicherheit.md) stehen in WEIGHTS. "Nicht prüfbar"
(DNS-Fehler) gibt 0 Punkte: unbekannt ist nicht verdächtig.
"""
from __future__ import annotations

import email
import logging
import re
import unicodedata
from dataclasses import asdict, dataclass, field
from email.message import Message
from email.utils import getaddresses, parseaddr
from functools import lru_cache
from typing import Any

from ..config import settings
from . import received, smime, spf
from .dns import Resolver, get_resolver

logger = logging.getLogger(__name__)

LEVELS = (  # (ab Punktzahl, Schlüssel, Anzeige)
    (75, "trusted", "vertrauenswürdig"),
    (45, "normal", "unauffällig"),
    (25, "caution", "Vorsicht"),
    (0, "suspicious", "verdächtig"),
)
REVIEW_LEVELS = ("caution", "suspicious")

WEIGHTS = {
    "dkim_aligned": 25, "dkim_valid_other": 5, "dkim_invalid": -25,
    "dmarc_pass": 10, "dmarc_fail_enforced": -35, "dmarc_fail_none": -15,
    "spf_pass": 5, "spf_fail": -25, "spf_softfail": -10,
    "reported_pass": 8, "reported_fail": -20,
    "smime_valid": 20, "smime_invalid": -20, "smime_other_signer": -10,
    "lookalike": -40, "confusable": -40, "display_name_mismatch": -30, "reply_to_differs": -15,
    "return_path_differs": -3, "idn": -5, "first_contact": -5, "disposable": -15,
    "tls13": 3, "tls_weak": -10, "mta_sts": 2,
    "dmarc_reject_policy": 5, "spf_strict": 2, "dnssec": 2, "bimi_vmc": 3,
}


@dataclass
class Reason:
    code: str
    text: str
    weight: int


@dataclass
class TrustReport:
    score: int
    level: str
    label: str
    from_domain: str | None
    reasons: list[Reason] = field(default_factory=list)
    checks: dict[str, Any] = field(default_factory=dict)

    @property
    def review_required(self) -> bool:
        return self.level in REVIEW_LEVELS

    def to_dict(self) -> dict[str, Any]:
        return asdict(self) | {"review_required": self.review_required}


# Domains --------------------------------------------------------------------------------------
@lru_cache(maxsize=1)
def _psl():
    from publicsuffixlist import PublicSuffixList

    return PublicSuffixList()  # Liste aus dem Paket, kein Download


def domain_of(address: str | None) -> str | None:
    if not address or "@" not in address:
        return None
    domain = address.rsplit("@", 1)[1].strip().strip(">").rstrip(".").lower()
    return domain or None


def org_domain(domain: str | None) -> str | None:
    if not domain:
        return None
    try:
        ascii_domain = domain.encode("idna").decode("ascii") if not domain.isascii() else domain
    except UnicodeError:
        ascii_domain = domain
    return _psl().privatesuffix(ascii_domain) or ascii_domain


# Ähnliche Domains ---------------------------------------------------------------------------------
_CONFUSABLE = str.maketrans({
    "а": "a", "е": "e", "о": "o", "р": "p", "с": "c", "х": "x", "у": "y", "і": "i", "ј": "j", "ԁ": "d", "ɡ": "g",
    "ո": "n", "ν": "v", "ο": "o", "α": "a", "ı": "i", "ӏ": "l", "ѕ": "s", "ԛ": "q", "ԝ": "w", "һ": "h", "к": "k",
    "м": "m", "т": "t", "в": "b", "ł": "l", "ø": "o", "ß": "ss",
})
_ASCII_LOOKS = (("rn", "m"), ("vv", "w"), ("0", "o"), ("1", "l"), ("l", "i"), ("5", "s"), ("3", "e"), ("cl", "d"))


def _unicode_domain(domain: str) -> str:
    labels = []
    for label in domain.split("."):
        if label.startswith("xn--"):
            try:
                label = label.encode("ascii").decode("idna")
            except UnicodeError:
                pass
        labels.append(label)
    return ".".join(labels)


def skeleton(domain: str) -> str:
    """Vereinfachte Form zum Vergleich: verwechselbare Zeichen und Ziffern auf Buchstaben."""
    text = unicodedata.normalize("NFKD", _unicode_domain(domain).lower()).translate(_CONFUSABLE)
    text = "".join(c for c in text if not unicodedata.combining(c))
    for old, new in _ASCII_LOOKS:
        text = text.replace(old, new)
    return text.replace("-", "")


def _distance(a: str, b: str, limit: int = 3) -> int:
    if abs(len(a) - len(b)) > limit:
        return limit + 1
    previous = list(range(len(b) + 1))
    for i, ca in enumerate(a, 1):
        current = [i]
        for j, cb in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (ca != cb)))
        previous = current
    return previous[-1]


def lookalike_of(domain: str, references: set[str]) -> tuple[str, str] | None:
    """(ähnliche bekannte Domain, Art) oder None. Art: confusable | edit."""
    org = org_domain(domain) or domain
    own = skeleton(org)
    for ref in sorted(references):
        if not ref or ref == org:
            continue
        if skeleton(ref) == own:
            return ref, "confusable"
        name_a, name_b = org.split(".", 1)[0], ref.split(".", 1)[0]
        if len(name_b) >= 4 and (_distance(org, ref) <= (1 if len(name_b) < 6 else 2)
                                 or (name_a != name_b and _distance(name_a, name_b) <= 1 and len(name_a) >= 5)):
            return ref, "edit"
        if len(name_b) >= 5 and name_b in name_a and name_a != name_b and org.rsplit(".", 1)[-1] == ref.rsplit(".", 1)[-1]:
            return ref, "edit"  # kunde-bank.de neben bank.de
    return None


# Kopfzeilen --------------------------------------------------------------------------------------
_TAG = re.compile(r"\b(dkim|spf|dmarc)\s*=\s*([a-z]+)", re.I)


# smtp.mailfrom ist eine Adresse (local@domain) oder nur die Domain (RFC 8601)
_MAILFROM = re.compile(r"\bsmtp\.mailfrom\s*=\s*\"?(?:[^@\s;\"]*@)?([a-z0-9.-]+)", re.I)


def _authserv(text: str) -> str:
    return text.split(";", 1)[0].strip().split()[0].lower() if text.strip() else ""


def reported_results(msg: Message, trusted_ids: set[str] | frozenset[str] = frozenset()) -> dict[str, Any] | None:
    """Authentication-Results eines vertrauenswürdigen Servers (authserv-id am Postfach oder global).

    Ohne eingetragene Kennung zählt kein Kopf: Absender können beliebige Authentication-Results
    mitschicken. Received-SPF wird aus demselben Grund nie gewertet.
    """
    trusted = {t.strip().lower() for t in [*settings.trusted_authserv_ids, *trusted_ids] if t and t.strip()}
    if not trusted:
        return None
    for header in msg.get_all("Authentication-Results") or []:
        text = " ".join(str(header).split())
        if _authserv(text) not in trusted:
            continue
        result: dict[str, Any] = {"source": "Authentication-Results", "authserv_id": text.split(";", 1)[0].strip()[:100]}
        for key, value in _TAG.findall(text):
            result.setdefault(key.lower(), value.lower())
        mailfrom = _MAILFROM.search(text)
        if mailfrom:
            result["spf_domain"] = mailfrom.group(1).lower().strip(".")
        return result
    return None


def untrusted_authservs(msg: Message, limit: int = 5) -> list[str]:
    """Kennungen vorhandener, aber nicht eingetragener Authentication-Results (Hilfe beim Eintragen)."""
    found = [_authserv(" ".join(str(h).split()))[:100] for h in msg.get_all("Authentication-Results") or []]
    return list(dict.fromkeys(f for f in found if f))[:limit]


def _dkim_domains(msg: Message) -> list[str]:
    out = []
    for header in msg.get_all("DKIM-Signature") or []:
        match = re.search(r"\bd\s*=\s*([^;\s]+)", str(header))
        out.append(match.group(1).lower() if match else "")
    return out


# Prüfungen ---------------------------------------------------------------------------------------
def _aligned(domain: str | None, from_domain: str | None, strict: bool) -> bool:
    if not domain or not from_domain:
        return False
    if strict:
        return domain == from_domain
    return org_domain(domain) == org_domain(from_domain)


def check_dkim(raw: bytes, msg: Message, from_domain: str | None, resolver: Resolver) -> dict[str, Any]:
    domains = _dkim_domains(msg)
    if not domains:
        return {"present": False, "signatures": []}
    import dkim

    unreachable = {"flag": False}

    def dnsfunc(name: str, timeout: int = 5) -> bytes:
        answer = resolver.query(name.decode() if isinstance(name, bytes) else name, "TXT")
        if answer is None:
            unreachable["flag"] = True
            return b""
        return "".join(answer.records).encode() if answer.records else b""

    signatures = []
    for index, domain in enumerate(domains[:5]):
        unreachable["flag"] = False
        try:
            valid = bool(dkim.DKIM(raw, timeout=int(settings.dns_timeout_seconds) or 2).verify(idx=index, dnsfunc=dnsfunc))
        except Exception as exc:  # noqa: BLE001 - kaputte Signaturen dürfen nichts abbrechen
            logger.info("DKIM-Prüfung fehlgeschlagen (%s)", exc.__class__.__name__)
            valid = False
        status = "temperror" if unreachable["flag"] and not valid else ("pass" if valid else "fail")
        signatures.append({"domain": domain[:253], "result": status, "aligned": _aligned(domain, from_domain, False)})
    return {"present": True, "signatures": signatures}


def parse_dmarc(record: str) -> dict[str, str]:
    tags = {}
    for part in record.split(";"):
        if "=" in part:
            key, _, value = part.partition("=")
            tags[key.strip().lower()] = value.strip().lower()
    return tags


def dmarc_policy(from_domain: str, resolver: Resolver) -> tuple[dict[str, str] | None, bool, bool]:
    """(Tags, prüfbar, DNSSEC-bestätigt) für _dmarc.<domain>, sonst _dmarc.<Organisationsdomain>."""
    org = org_domain(from_domain)
    for name, is_sub in ((from_domain, False), (org, True)):
        if not name or (is_sub and name == from_domain):
            continue
        answer = resolver.query(f"_dmarc.{name}", "TXT")
        if answer is None:
            return None, False, False
        records = [r for r in answer.records if r.lower().startswith("v=dmarc1")]
        if len(records) == 1:
            tags = parse_dmarc(records[0])
            if is_sub and "sp" in tags:
                tags["p"] = tags["sp"]
            return tags, True, answer.authenticated
    return None, True, False


def _txt_starts(name: str, prefix: str, resolver: Resolver) -> bool | None:
    answer = resolver.query(name, "TXT")
    if answer is None:
        return None
    return any(r.lower().startswith(prefix) for r in answer.records)


def _bimi(domain: str, resolver: Resolver) -> dict[str, Any] | None:
    answer = resolver.query(f"default._bimi.{domain}", "TXT")
    if answer is None:
        return None
    for record in answer.records:
        if record.lower().startswith("v=bimi1"):
            tags = parse_dmarc(record)
            return {"present": True, "certificate": bool(tags.get("a"))}
    return {"present": False, "certificate": False}


def _first_address(msg: Message, header: str) -> str | None:
    values = getaddresses([str(v) for v in msg.get_all(header) or []])
    return values[0][1].strip().lower() if values and values[0][1] else None


def assess(raw: bytes, *, known_domains: set[str] | frozenset[str] = frozenset(),
           own_domains: set[str] | frozenset[str] = frozenset(), disposable: bool = False,
           resolver: Resolver | None = None, roots: tuple | None = None,
           trusted_authserv_ids: set[str] | frozenset[str] = frozenset()) -> TrustReport:
    resolver = resolver or get_resolver()
    msg = email.message_from_bytes(raw)
    name, from_address = parseaddr(str(msg.get("From") or ""))
    from_address = from_address.strip().lower() or None
    from_domain = domain_of(from_address)
    reasons: list[Reason] = []
    checks: dict[str, Any] = {}

    def add(code: str, text: str, weight_key: str | None = None) -> None:
        reasons.append(Reason(code, text, WEIGHTS.get(weight_key or code, 0)))

    hops = received.parse_chain([str(h) for h in msg.get_all("Received") or []])
    ip = received.connecting_ip(hops)
    return_path = _first_address(msg, "Return-Path")
    reply_to = _first_address(msg, "Reply-To")
    checks["addresses"] = {"from_domain": from_domain, "reply_to_domain": domain_of(reply_to),
                           "return_path_domain": domain_of(return_path), "connecting_ip": ip}

    # DKIM
    dkim_result = check_dkim(raw, msg, from_domain, resolver) if from_domain else {"present": False, "signatures": []}
    checks["dkim"] = dkim_result
    sigs = dkim_result["signatures"]
    dkim_aligned_pass = any(s["result"] == "pass" and s["aligned"] for s in sigs)
    if dkim_aligned_pass:
        add("dkim_aligned", "DKIM gültig und passend zur Absenderdomain")
    elif any(s["result"] == "pass" for s in sigs):
        other = next(s["domain"] for s in sigs if s["result"] == "pass")
        add("dkim_valid_other", f"DKIM gültig, aber für eine andere Domain ({other})")
    elif any(s["result"] == "fail" for s in sigs):
        add("dkim_invalid", "DKIM-Signatur ungültig (Mail verändert oder gefälscht)")
    elif sigs:
        add("dkim_unchecked", "DKIM-Signatur nicht prüfbar (DNS nicht erreichbar)")

    # Vom vertrauenswürdigen Mailserver gemeldet (Standard: keiner eingetragen)
    reported = reported_results(msg, trusted_authserv_ids)
    checks["reported"] = reported
    checks["reported_untrusted"] = [a for a in untrusted_authservs(msg)
                                    if not reported or a != str(reported.get("authserv_id", "")).split()[0].lower()]

    # SPF: nur aus dem vertrauenswürdigen Kopf; eigene Rechnung nur als ungewertete Schätzung
    spf_domain = domain_of(return_path) or from_domain
    estimate = spf.evaluate(spf_domain, ip, resolver) if spf_domain else spf.SpfResult("none")
    reported_spf = (reported or {}).get("spf")
    spf_state = reported_spf if reported_spf else "not_checked"
    if reported and reported.get("spf_domain"):
        spf_domain = reported["spf_domain"]
    checks["spf"] = {"domain": spf_domain, "result": spf_state, "source": "authentication-results" if reported_spf else None,
                     "aligned": _aligned(spf_domain, from_domain, False), "policy": estimate.all_qualifier,
                     "estimate": {"ip": ip, "result": estimate.result}}
    if spf_state == "pass":
        add("spf_pass", "SPF (vom Mailserver gemeldet): Absender-Server ist für die Domain zugelassen")
    elif spf_state == "fail":
        add("spf_fail", "SPF (vom Mailserver gemeldet): Absender-Server ist für die Domain nicht zugelassen")
    elif spf_state == "softfail":
        add("spf_softfail", "SPF (vom Mailserver gemeldet): Absender-Server eher nicht zugelassen (~all)")

    # DMARC
    tags, dmarc_checkable, dnssec = dmarc_policy(from_domain, resolver) if from_domain else (None, True, False)
    policy = tags.get("p", "none") if tags else None
    dmarc_state = "temperror" if not dmarc_checkable else "none"
    reported_dmarc = (reported or {}).get("dmarc")
    if tags:
        dkim_ok = any(s["result"] == "pass" and _aligned(s["domain"], from_domain, tags.get("adkim") == "s") for s in sigs)
        spf_ok = spf_state == "pass" and _aligned(spf_domain, from_domain, tags.get("aspf") == "s")
        if dkim_ok or spf_ok or reported_dmarc == "pass":
            dmarc_state = "pass"
            add("dmarc_pass", "DMARC bestanden")
        elif any(s["result"] == "temperror" for s in sigs) or spf_state == "temperror":
            dmarc_state = "temperror"
        elif spf_state == "not_checked" and reported_dmarc != "fail":
            # Ohne SPF-Ergebnis ist ein Fehlschlag nicht sicher: DMARC könnte über SPF bestanden sein
            dmarc_state = "not_checked"
        else:
            dmarc_state = "fail"
            if policy in ("reject", "quarantine"):
                add("dmarc_fail_enforced", f"DMARC nicht bestanden, die Domain verlangt '{policy}'")
            else:
                add("dmarc_fail_none", "DMARC nicht bestanden (Richtlinie none)")
        if policy == "reject":
            add("dmarc_reject_policy", "DMARC-Richtlinie reject (Domain schützt sich gegen Fälschung)")
    elif reported_dmarc == "pass":  # eigener DNS nicht erreichbar, vertrauenswürdiger Server meldet bestanden
        dmarc_state = "pass"
        add("dmarc_pass", "DMARC bestanden (vom Mailserver gemeldet)")
    checks["dmarc"] = {"result": dmarc_state, "policy": policy,
                       "alignment": {"dkim": tags.get("adkim", "r") if tags else None,
                                     "spf": tags.get("aspf", "r") if tags else None}}

    own_verdict = dkim_aligned_pass or dmarc_state in ("pass", "fail")
    if reported and not own_verdict:
        values = [reported.get(k) for k in ("dmarc", "dkim") if reported.get(k)]
        if reported.get("dkim") == "pass":
            add("reported_pass", f"Mailserver {reported['authserv_id'][:60]} meldet: DKIM bestanden")
        elif any(v in ("fail", "permerror") for v in values):
            add("reported_fail", f"Mailserver {reported['authserv_id'][:60]} meldet: Absenderprüfung nicht bestanden")

    # S/MIME, PGP
    sm = smime.check(msg, raw, from_address, roots=roots)
    checks["smime"] = sm.to_dict()
    if sm.kind == "smime":
        if sm.valid and sm.chain_trusted and sm.matches_from:
            add("smime_valid", f"S/MIME-Signatur gültig ({sm.signer_email})")
        elif sm.valid and sm.matches_from is False:
            add("smime_other_signer", "S/MIME-Signatur von einer anderen Adresse als dem Absender")
        elif sm.valid is False:
            add("smime_invalid", f"S/MIME-Signatur ungültig: {sm.error}")
        elif sm.valid and not sm.chain_trusted:
            add("smime_untrusted", "S/MIME-Signatur mathematisch gültig, Zertifikat nicht von bekannter Stelle")
    elif sm.kind == "pgp":
        add("pgp", "PGP-signiert (nicht geprüft)")

    # Transport
    summary = received.transport(hops)
    sts = _txt_starts(f"_mta-sts.{from_domain}", "v=stsv1", resolver) if from_domain else None
    checks["tls"] = {"weakest": summary.weakest, "first_hop": summary.first_hop, "external_hops": summary.hops,
                     "mta_sts": sts}
    if summary.weakest == "TLS1.3":
        add("tls13", "Transport mit TLS 1.3 verschlüsselt")
    elif summary.weakest in ("none",):
        add("tls_weak", "Mail wurde unverschlüsselt übertragen")
    elif summary.weakest in ("TLS1.0", "TLS1.1", "SSL3"):
        add("tls_weak", f"Mail mit veraltetem {summary.weakest.replace('TLS', 'TLS ')} übertragen")
    if sts:
        add("mta_sts", "Domain verlangt verschlüsselte Zustellung (MTA-STS)")

    # Haltung der Domain (nur Hinweise)
    posture: dict[str, Any] = {"spf": estimate.all_qualifier, "dmarc": policy, "mta_sts": sts}
    if from_domain:
        posture["tls_rpt"] = _txt_starts(f"_smtp._tls.{from_domain}", "v=tlsrptv1", resolver)
        posture["dnssec"] = True if dnssec else "unbekannt"
        bimi = _bimi(org_domain(from_domain) or from_domain, resolver)
        posture["bimi"] = (None if bimi is None else "mit Markenzertifikat (angegeben, nicht geprüft)"
                           if bimi["certificate"] else "vorhanden" if bimi["present"] else "nein")
        if estimate.all_qualifier == "-all":
            add("spf_strict", "SPF-Eintrag streng (-all)")
        if dnssec:
            add("dnssec", "DNSSEC bestätigt")
        if bimi and bimi["certificate"]:
            add("bimi_vmc", "BIMI mit Markenzertifikat angegeben (nicht geprüft)")
    checks["posture"] = posture

    # Ähnliche Domains und Abweichungen
    known = {org_domain(d) or d for d in known_domains if d}
    own = {org_domain(d) or d for d in own_domains if d}
    lookalike = None
    if from_domain:
        org = org_domain(from_domain)
        hit = lookalike_of(from_domain, (known | own) - {org})
        if hit:
            lookalike = {"domain": hit[0], "kind": hit[1]}
            add("confusable" if hit[1] == "confusable" else "lookalike", f"Domain ähnelt {hit[0]}")
        elif "xn--" in from_domain or not from_domain.isascii():
            add("idn", f"Internationalisierte Domain ({_unicode_domain(from_domain)})")
        if org not in known and org not in own:
            add("first_contact", "Erster Kontakt von dieser Domain")
        if disposable:
            add("disposable", "Wegwerf-Adresse (Liste bekannter Wegwerf-Domains)")
    rt = domain_of(reply_to)
    if rt and from_domain and org_domain(rt) != org_domain(from_domain):
        add("reply_to_differs", f"Antwortadresse weicht ab ({rt})")
    rp = domain_of(return_path)
    if rp and from_domain and org_domain(rp) != org_domain(from_domain):
        add("return_path_differs", f"Rücklaufadresse gehört zu einer anderen Domain ({rp})")
    named = re.findall(r"[\w.+-]+@([\w-]+(?:\.[\w-]+)+)", name or "")
    if from_domain and any(org_domain(d.lower()) != org_domain(from_domain) for d in named):
        add("display_name_mismatch", "Anzeigename enthält eine Adresse einer anderen Domain")
    checks["lookalike"] = lookalike

    score = max(0, min(100, 50 + sum(r.weight for r in reasons)))
    level, label = next((key, text) for floor, key, text in LEVELS if score >= floor)
    return TrustReport(score, level, label, from_domain, reasons, checks)


def badge(report: dict[str, Any] | None) -> dict[str, Any] | None:
    """Kurzform für Listen: Stufe und Punktzahl."""
    if not report:
        return None
    return {"level": report.get("level"), "label": report.get("label"), "score": report.get("score")}


__all__ = ["LEVELS", "REVIEW_LEVELS", "WEIGHTS", "Reason", "TrustReport", "assess", "badge", "domain_of",
           "lookalike_of", "org_domain", "reported_results", "skeleton"]
