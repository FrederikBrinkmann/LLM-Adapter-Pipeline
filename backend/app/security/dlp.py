"""Prüfung ausgehender Antworten (vor "Als Entwurf ablegen" und vor dem Senden).

Erlaubt sind nur Angaben, die aus dieser Mail oder aus den eigenen Einstellungen stammen:

- Empfänger: immer der Absender des Vorgangs (prüfen die Routen).
- E-Mail-Adressen, IBANs und Telefonnummern im Text müssen in der ursprünglichen Mail, in der
  Signatur oder in den Einstellungen des Mandanten (Absendername, Absenderadresse) vorkommen.
- Keine Daten aus anderen Vorgängen: Absenderadressen und IBANs anderer Vorgänge des Mandanten
  sind ausdrücklich verboten, auch wenn sie sonst unauffällig wären.
- Links nur zu Domains aus der Liste des Mandanten (url_allowlist), zur eigenen Absenderdomain
  oder zu Domains aus der Signatur.

Verstöße blockieren die Aktion mit einer deutschen Erklärung; der Mensch kann den Text ändern.
Im Protokoll stehen nur die Arten der Verstöße, nie die Werte.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from sqlmodel import Session, select

from ..db import Job, Mailbox, Tenant
from .urls import extract_urls, normalize_domain, parents, url_domains
from .validation import find_ibans

_EMAIL = re.compile(r"[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
_PHONE = re.compile(r"(?<![\w+])(?:\+\d{1,3}[ /-]?|\b0)\d{1,5}(?:[ /-]?\d{2,8}){1,4}\b")
OTHER_JOBS_LIMIT = 2000
OTHER_TEXTS_LIMIT = 200

MESSAGES = {
    "foreign_email": "E-Mail-Adresse {item} stammt weder aus dieser Mail noch aus Ihren Einstellungen",
    "foreign_iban": "IBAN {item} stammt weder aus dieser Mail noch aus Ihren Einstellungen",
    "foreign_phone": "Telefonnummer {item} stammt weder aus dieser Mail noch aus Ihren Einstellungen",
    "other_job_email": "E-Mail-Adresse {item} gehört zu einem anderen Vorgang",
    "other_job_iban": "IBAN {item} gehört zu einem anderen Vorgang",
    "url_not_allowed": "Link zu {item} ist nicht freigegeben (Liste erlaubter Domains in den Einstellungen)",
    "remote_image": "Bilder und Bild-Links ({item}) sind in Antworten nicht erlaubt (Nachladen verrät Lesen und Daten)",
}
# Markdown-Bilder und HTML-Bilder: beim Anzeigen lädt das Mailprogramm die Adresse (Tracking, Datenabfluss per URL)
_IMAGE = re.compile(r"!\[[^\]\n]{0,300}\]\s{0,3}\(|<\s{0,3}img\b|\bsrc\s{0,3}=", re.I)


@dataclass
class Violation:
    code: str
    item: str

    @property
    def message(self) -> str:
        return MESSAGES[self.code].format(item=self.item)


def _digits(value: str) -> str:
    digits = re.sub(r"\D", "", value)
    return "49" + digits[1:] if digits.startswith("0") and not digits.startswith("00") else digits.lstrip("0")


def _phones(text: str) -> dict[str, str]:
    """Normalisierte Nummer -> Schreibweise im Text."""
    return {_digits(m.group(0)): m.group(0).strip() for m in _PHONE.finditer(text or "")
            if 7 <= len(re.sub(r"\D", "", m.group(0))) <= 15}


def _emails(text: str) -> set[str]:
    return {m.group(0).lower().rstrip(".") for m in _EMAIL.finditer(text or "")}


def _mask(value: str) -> str:
    """Für die Anzeige gekürzt: genug zum Wiederfinden im Text."""
    return value if len(value) <= 12 else f"{value[:6]}…{value[-4:]}"


def check(session: Session, job: Job, body: str, *, mailbox: Mailbox | None = None,
          signature: str = "") -> list[Violation]:
    tenant = session.get(Tenant, job.tenant_id)
    tenant_settings: dict[str, Any] = (tenant.settings if tenant else None) or {}
    own_text = "\n".join(str(v) for v in (
        job.input_text, job.subject, job.sender_email, job.sender_name, signature,
        tenant_settings.get("signature"), tenant_settings.get("sender_email"), tenant_settings.get("sender_name"),
        mailbox.from_email if mailbox else None, mailbox.username if mailbox else None,
        mailbox.from_name if mailbox else None,
    ) if v)
    allowed_emails = _emails(own_text)
    allowed_ibans = set(find_ibans(own_text))
    allowed_phones = _phones(own_text)

    others = session.exec(
        select(Job.sender_email, Job.result_json).where(Job.tenant_id == job.tenant_id, Job.id != job.id)
        .order_by(Job.id.desc()).limit(OTHER_JOBS_LIMIT)
    ).all()
    other_emails = {str(e).lower() for e, _ in others if e} - allowed_emails
    other_ibans: set[str] = set()
    # IBANs aus dem Text der letzten Vorgänge (auch wenn das Modell sie nicht ausgelesen hat)
    for text in session.exec(select(Job.input_text).where(Job.tenant_id == job.tenant_id, Job.id != job.id)
                             .order_by(Job.id.desc()).limit(OTHER_TEXTS_LIMIT)).all():
        other_ibans.update(find_ibans((text or "")[:20_000]))
    for _, result in others:
        for item in ((result or {}).get("fields") or {}).values():
            value = item.get("value") if isinstance(item, dict) else None
            if isinstance(value, str):
                other_ibans.update(find_ibans(value))
    other_ibans -= allowed_ibans

    violations: list[Violation] = []
    image = _IMAGE.search(body or "")
    if image:
        violations.append(Violation("remote_image", image.group(0)[:40].strip()))
    for address in sorted(_emails(body)):
        if address in other_emails:
            violations.append(Violation("other_job_email", address))
        elif address not in allowed_emails:
            violations.append(Violation("foreign_email", address))
    for iban in find_ibans(body):
        if iban in other_ibans:
            violations.append(Violation("other_job_iban", _mask(iban)))
        elif iban not in allowed_ibans:
            violations.append(Violation("foreign_iban", _mask(iban)))
    for phone, written in sorted(_phones(body).items()):
        if phone not in allowed_phones:
            violations.append(Violation("foreign_phone", written))

    allowed_domains = {normalize_domain(str(d)) for d in tenant_settings.get("url_allowlist") or []}
    allowed_domains |= {normalize_domain(str(v).rsplit("@", 1)[1]) for v in allowed_emails & _emails(
        "\n".join(str(x) for x in (signature, tenant_settings.get("signature"), tenant_settings.get("sender_email")) if x))}
    for value in (mailbox.from_email if mailbox else None, tenant_settings.get("sender_email")):
        if value and "@" in value:
            allowed_domains.add(normalize_domain(value.rsplit("@", 1)[1]))
    allowed_domains.update(url_domains(extract_urls(signature or "")))
    allowed_domains.update(url_domains(extract_urls(str(tenant_settings.get("signature") or ""))))
    allowed_domains.discard(None)
    for domain in sorted(set(url_domains(extract_urls(body)))):
        if not any(parent in allowed_domains for parent in parents(domain)):
            violations.append(Violation("url_not_allowed", domain))
    return violations


def explain(violations: list[Violation]) -> dict[str, Any]:
    return {
        "code": "dlp_blocked",
        "message": "Die Antwort enthält Angaben, die nicht aus dieser Mail stammen. Bitte prüfen und den Text "
                   "anpassen: " + "; ".join(v.message for v in violations[:5]),
        "violations": [{"code": v.code, "item": v.item, "message": v.message} for v in violations[:20]],
    }


__all__ = ["MESSAGES", "Violation", "check", "explain"]
