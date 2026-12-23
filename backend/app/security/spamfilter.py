"""Spam und unerwünschte Inhalte erkennen, bevor das Sprachmodell die Mail sieht.

Nachvollziehbar statt Blackbox: Jedes Signal hat ein festes Gewicht und einen deutschen Grund.
Die Summe (0–100) ergibt das Urteil:

- ab der Spam-Schwelle (Mandant, Standard 70): "Spam/Unerwünscht". Kein Sprachmodell, keine
  Zustellung, keine Antwort. Der Vorgang bleibt in der Ansicht "Spam" und lässt sich mit
  "Kein Spam" freigeben. Im Postfach selbst wird nichts verschoben oder gelöscht.
- ab der Verdachts-Schwelle (Standard 40): normale Verarbeitung, aber Prüfung durch einen Menschen.

Signale: Sperrlisten (Phishing, Schadsoftware, Erwachsenen-Inhalte, Wegwerf-Adressen), optional
DNS-Sperrlisten, das Spam-Urteil des Mailservers (X-Spam-*), Inhalt (Schlüsselwörter für
Erwachsenen-Inhalte, Pharma, Glücksspiel, Krypto-Betrug, typische Spam-Sätze, Kurz-URLs, viele
Links, Betreff in Großbuchstaben) und das Absender-Vertrauen.

Bilder und Anhänge prüft dieser Filter nicht. Haken für später: ATTACHMENT_CLASSIFIERS (eine
Funktion je Prüfung, die Angaben zum Anhang bekommt und Signale liefert), siehe docs/sicherheit.md.
"""
from __future__ import annotations

import re
from dataclasses import asdict, dataclass, field
from email.message import Message
from typing import Any, Callable

from ..config import settings
from . import dnsbl, urls as url_tools
from .feeds import FeedStore, get_store

MAX_SCORE = 100


@dataclass
class SpamSignal:
    code: str
    text: str
    weight: int


@dataclass
class SpamReport:
    score: int
    verdict: str  # clean | suspect | spam
    signals: list[SpamSignal] = field(default_factory=list)
    checks: dict[str, Any] = field(default_factory=dict)
    enabled: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class SpamConfig:
    enabled: bool = True
    threshold: int = 70
    suspect_threshold: int = 40

    @classmethod
    def for_tenant(cls, tenant_settings: dict[str, Any] | None) -> "SpamConfig":
        raw = (tenant_settings or {}).get("spam_filter") or {}
        threshold = int(raw.get("threshold") or settings.spam_threshold)
        suspect = int(raw.get("suspect_threshold") or min(settings.spam_suspect_threshold, threshold))
        return cls(bool(raw.get("enabled", True)), max(1, min(threshold, 100)), max(1, min(suspect, threshold)))


def _rx(*words: str) -> re.Pattern[str]:
    return re.compile("|".join(words), re.IGNORECASE)


# (Code, Gewicht, Grund, Muster). Wortgrenzen überall: "Erwachsenenbildung" oder ein medizinisches
# "Geschlecht/Sex" lösen nichts aus.
CONTENT_RULES: tuple[tuple[str, int, str, re.Pattern[str]], ...] = (
    ("adult", 45, "Erwachsenen-Inhalte", _rx(
        r"\bporn\w*", r"\bporno\w*", r"\bxxx\b", r"\bsex(?:cam|chat|date|dates|treffen|kontakte?|video|videos|bilder|"
        r"filme?|toys?)\b", r"\bnacktbilder\b", r"\bnacktfotos\b", r"\bnudes?\b", r"\bcamgirls?\b", r"\bonlyfans\b",
        r"\bhei(?:ß|ss)e singles\b", r"\bhot singles\b", r"\bmilfs?\b", r"\bhookups?\b", r"\bseitensprung\w*",
        r"\berotik(?:chat|kontakte?|cam)\b", r"\badult (?:dating|content|videos?)\b", r"\bescortservice\b")),
    ("pharma", 30, "Arzneimittel-Werbung", _rx(
        r"\bviagra\b", r"\bcialis\b", r"\blevitra\b", r"\btramadol\b", r"\bxanax\b", r"\bpotenzmittel\w*",
        r"\bohne rezept\b", r"\bwithout (?:a )?prescription\b", r"\bpenis ?enlargement\b", r"\bpenisvergr\w+")),
    ("gambling", 25, "Glücksspiel-Werbung", _rx(
        r"\bonline[- ]?casino\w*", r"\bfree spins\b", r"\bfreispiele\b", r"\bcasino bonus\b", r"\bjackpot\b",
        r"\bsportwetten[- ]bonus\b", r"\bslot machines?\b")),
    ("crypto_scam", 30, "Krypto- oder Anlagebetrug", _rx(
        r"\bguaranteed (?:returns?|profits?)\b", r"\bgarantierte? (?:rendite|gewinne?)\b",
        r"\bdouble your (?:bitcoin|crypto|money)\b", r"\bbitcoin[- ]investment\b", r"\bkrypto[- ]?(?:bot|trading)\b"
        r"[^.\n]{0,40}\bgewinn", r"\b(?:passives einkommen|passive income)\b[^.\n]{0,40}\b(?:täglich|daily|garantiert)")),
    ("spam_phrase", 20, "Typische Spam-Formulierungen", _rx(
        r"\byou(?:'ve| have) won\b", r"\bsie haben gewonnen\b", r"\blotter(?:y|ie) (?:winner|gewinn\w*)\b",
        r"\bunclaimed (?:funds|inheritance)\b", r"\b(?:erbschaft|inheritance)\b[^.\n]{0,60}\bmillion",
        r"\b100\s?% (?:kostenlos|free|gratis)\b", r"\bact now\b", r"\blimited time offer\b",
        r"\babnehmen ohne\b", r"\blose weight fast\b", r"\bnigerian prince\b", r"\bdear (?:friend|beneficiary)\b",
        r"\bwork from home\b[^.\n]{0,40}\$", r"\bverdienen sie\b[^.\n]{0,30}\b(?:€|euro)\b[^.\n]{0,20}\bpro tag\b")),
)
_SCORE_HEADER = re.compile(r"(?:score|hits)\s*=\s*(-?\d+(?:\.\d+)?)", re.IGNORECASE)

# Haken für eine spätere Prüfung von Bildern und Anhängen (Sandbox): f(anhang) -> [SpamSignal]
ATTACHMENT_CLASSIFIERS: list[Callable[[dict[str, Any]], list[SpamSignal]]] = []


def provider_verdict(msg: Message | None) -> SpamSignal | None:
    """X-Spam-Flag, X-Spam-Status, X-Spam-Score, X-Spam-Level des empfangenden Servers."""
    if msg is None or not settings.spam_provider_headers:
        return None
    flag = str(msg.get("X-Spam-Flag") or "").strip().lower()
    status = str(msg.get("X-Spam-Status") or "").strip().lower()
    level = str(msg.get("X-Spam-Level") or "").strip()
    score_text = str(msg.get("X-Spam-Score") or "")
    score = None
    match = _SCORE_HEADER.search(status) or re.match(r"^\s*(-?\d+(?:\.\d+)?)", score_text)
    if match:
        try:
            score = float(match.group(1))
        except ValueError:
            score = None
    if flag == "yes" or status.startswith("yes"):
        return SpamSignal("provider_flag", "Der Mailserver hat die Mail als Spam markiert", 50)
    if (score is not None and score >= 5) or level.count("*") >= 5:
        return SpamSignal("provider_score", "Hoher Spam-Wert vom Mailserver", 30)
    return None


def assess(*, text: str, subject: str | None = None, links: list[str] | None = None,
           sender_domain: str | None = None, msg: Message | None = None, connecting_ip: str | None = None,
           trust_level: str | None = None, config: SpamConfig | None = None,
           store: FeedStore | None = None, attachments: list[dict[str, Any]] | None = None) -> SpamReport:
    config = config or SpamConfig()
    if not config.enabled:
        return SpamReport(0, "clean", [], {"disabled": True}, enabled=False)
    store = store or get_store()
    signals: list[SpamSignal] = []
    body = f"{subject or ''}\n{text or ''}"[:200_000]

    def add(code: str, text_: str, weight: int) -> None:
        if not any(s.code == code for s in signals):
            signals.append(SpamSignal(code, text_, weight))

    found_urls = url_tools.extract_urls(text, links)
    domains = url_tools.url_domains(found_urls)
    domains += [d for d in url_tools.text_domains(text) if d not in domains]
    checks: dict[str, Any] = {"urls": len(found_urls), "link_domains": domains[:20], "feeds": store.available}

    # Sperrlisten
    for hit in store.lookup(sender_domain):
        if hit.kind in ("phishing", "malware"):
            add("sender_blocklisted", f"Absenderdomain steht auf einer Sperrliste ({hit.kind})", 60)
        elif hit.kind == "adult":
            add("sender_adult", "Absenderdomain bietet Erwachsenen-Inhalte an", 40)
        elif hit.kind == "disposable":
            add("sender_disposable", "Absender nutzt eine Wegwerf-Adresse", 10)
    listed_links = []
    for domain in domains[:100]:
        for hit in store.lookup(domain, ("phishing", "malware", "adult")):
            listed_links.append({"domain": domain, "kind": hit.kind})
            if hit.kind == "adult":
                add("link_adult", f"Link zu Erwachsenen-Inhalten ({domain})", 50)
            else:
                add("link_blocklisted", f"Link zu einer bekannten Phishing- oder Schadsoftware-Domain ({domain})", 60)
    checks["listed_links"] = listed_links[:10]

    # DNS-Sperrlisten (optional)
    if settings.dnsbl_enabled:
        ip_hits, ip_failed = dnsbl.check_ip(connecting_ip)
        dom_hits, dom_failed = dnsbl.check_domains([d for d in [sender_domain, *domains] if d])
        checks["dnsbl"] = {"ip": [h.zone for h in ip_hits], "domains": [f"{h.target} ({h.zone})" for h in dom_hits],
                           "unavailable": ip_failed or dom_failed}
        if ip_hits:
            add("dnsbl_ip", "Einliefernder Server steht auf einer DNS-Sperrliste", 40)
        if dom_hits:
            add("dnsbl_domain", "Domain in der Mail steht auf einer DNS-Sperrliste", 50)

    # Urteil des Mailservers
    verdict = provider_verdict(msg)
    if verdict:
        add(verdict.code, verdict.text, verdict.weight)

    # Inhalt
    for code, weight, label, pattern in CONTENT_RULES:
        distinct = {m.group(0).lower() for m in pattern.finditer(body)}
        if distinct:
            # Mehrere verschiedene Treffer wiegen schwerer, höchstens doppelt
            add(code, label, min(weight + (len(distinct) - 1) * weight // 2, 2 * weight))
    shorteners = [d for d in domains if d in url_tools.SHORTENERS]
    if shorteners:
        add("shortener", f"Kurz-URL ({shorteners[0]})", 10 if len(shorteners) == 1 else 20)
    if len(found_urls) > 25:
        add("many_links", f"Sehr viele Links ({len(found_urls)})", 20)
    elif len(found_urls) > 10:
        add("many_links", f"Viele Links ({len(found_urls)})", 10)
    letters = [c for c in (subject or "") if c.isalpha()]
    if len(letters) >= 12 and sum(c.isupper() for c in letters) / len(letters) >= 0.8:
        add("caps_subject", "Betreff fast nur in Großbuchstaben", 10)
    if (subject or "").count("!") >= 3 or "$$$" in body or "€€€" in body:
        add("shouting", "Viele Ausrufezeichen oder Geldzeichen", 5)

    # Absender-Vertrauen
    if trust_level == "suspicious":
        add("sender_suspicious", "Absender ist verdächtig (Absender-Vertrauen)", 20)
    elif trust_level == "caution":
        add("sender_caution", "Absender mit Vorsicht behandeln (Absender-Vertrauen)", 10)

    for classifier in ATTACHMENT_CLASSIFIERS:
        for attachment in attachments or []:
            for signal in classifier(attachment):
                add(signal.code, signal.text, signal.weight)

    score = min(MAX_SCORE, sum(s.weight for s in signals))
    result = "spam" if score >= config.threshold else "suspect" if score >= config.suspect_threshold else "clean"
    return SpamReport(score, result, signals, checks)


__all__ = ["ATTACHMENT_CLASSIFIERS", "CONTENT_RULES", "SpamConfig", "SpamReport", "SpamSignal", "assess",
           "provider_verdict"]
