"""Prüfungen beim Eingang, vor dem Sprachmodell (für Mails aus Postfächern und für die API).

1. Bereinigung (sanitize): versteckter Text und unsichtbare Zeichen fliegen raus.
2. Absender-Vertrauen (nur Mails mit Kopfzeilen): eigene Prüfung von DKIM, SPF, DMARC ...
3. Spamfilter: Spam wird nicht ans Modell gegeben (Status spam).
4. Erkennung von Anweisungsversuchen: Quarantäne (Prüfung durch einen Menschen).

Ergebnis ist ein Dict für job.security, nur mit Zählwerten, Codes und Ergebnissen, nie mit Inhalten.
"""
from __future__ import annotations

import email
import logging
from dataclasses import dataclass, field
from typing import Any

from sqlmodel import Session, select

from ..config import settings
from ..db import Job, Mailbox, Tenant
from . import injection, sender_trust, spamfilter
from .feeds import get_store
from .received import connecting_ip, parse_chain
from .sanitize import sanitize_line, sanitize_text

logger = logging.getLogger(__name__)
KNOWN_SENDER_LIMIT = 2000


@dataclass
class MailContext:
    """Was nur bei Mails aus einem Postfach vorliegt."""

    raw: bytes | None = None
    removed: dict[str, int] = field(default_factory=dict)  # Bereinigung des HTML-Teils
    links: list[str] = field(default_factory=list)
    hidden_text: str = field(default="", repr=False)  # versteckter HTML-Text, nur zur Prüfung
    trusted_authserv_ids: frozenset[str] = frozenset()  # Authentication-Results dieser Server zählen


@dataclass
class Screened:
    text: str
    subject: str | None
    sender_name: str | None
    security: dict[str, Any]
    spam: bool
    injection_suspected: bool


def known_domains(session: Session, tenant_id: int, exclude_job: int | None = None) -> set[str]:
    rows = session.exec(
        select(Job.sender_email).where(Job.tenant_id == tenant_id, Job.sender_email.is_not(None))
        .order_by(Job.id.desc()).limit(KNOWN_SENDER_LIMIT)
    ).all()
    return {d for d in (sender_trust.domain_of(r) for r in rows) if d}


def own_domains(session: Session, tenant_id: int) -> set[str]:
    boxes = session.exec(select(Mailbox).where(Mailbox.tenant_id == tenant_id)).all()
    found = set()
    for box in boxes:
        for value in (box.from_email, box.username):
            domain = sender_trust.domain_of(value)
            if domain:
                found.add(domain)
    return found


def screen(session: Session, *, tenant_id: int, text: str, subject: str | None, sender_name: str | None,
           sender_email: str | None, injection_threshold: float | None = None,
           mail: MailContext | None = None) -> Screened:
    cleaned = sanitize_text(text)
    removed = dict(mail.removed) if mail else {}
    if mail and injection.hidden_has_instructions(mail.hidden_text):
        removed["hidden_instructions"] = 1
    for key, value in cleaned.removed.items():
        removed[key] = removed.get(key, 0) + value
    clean_subject = sanitize_line(subject)
    clean_name = sanitize_line(sender_name)
    security: dict[str, Any] = {"version": 1, "sanitize": removed}

    # Absender-Vertrauen
    trust = None
    msg = None
    ip = None
    store = get_store()
    sender_domain = sender_trust.domain_of(sender_email)
    disposable = bool(store.lookup(sender_domain, ("disposable",))) if sender_domain else False
    if mail and mail.raw:
        msg = email.message_from_bytes(mail.raw)
        ip = connecting_ip(parse_chain([str(h) for h in msg.get_all("Received") or []]))
        try:
            report = sender_trust.assess(mail.raw, known_domains=known_domains(session, tenant_id),
                                         own_domains=own_domains(session, tenant_id), disposable=disposable,
                                         trusted_authserv_ids=mail.trusted_authserv_ids)
            trust = report.to_dict()
        except Exception as exc:  # noqa: BLE001 - Prüfung darf den Eingang nie blockieren
            logger.warning("Absenderprüfung nicht möglich (%s)", exc.__class__.__name__)
            trust = {"score": 50, "level": "normal", "label": "unauffällig", "reasons": [],
                     "checks": {"error": "nicht prüfbar"}, "review_required": False}
        security["sender_trust"] = trust

    # Spam
    tenant = session.get(Tenant, tenant_id)
    config = spamfilter.SpamConfig.for_tenant(tenant.settings if tenant else None)
    spam = spamfilter.assess(text=cleaned.text, subject=clean_subject, links=mail.links if mail else None,
                             sender_domain=sender_domain, msg=msg, connecting_ip=ip,
                             trust_level=(trust or {}).get("level"), config=config, store=store)
    security["spam"] = spam.to_dict()

    # Anweisungsversuche
    threshold = settings.injection_threshold if injection_threshold is None else injection_threshold
    report = injection.detect(cleaned.text, subject=clean_subject, removed=removed, threshold=threshold)
    security["injection"] = report.to_dict()
    return Screened(cleaned.text, clean_subject, clean_name, security, spam.verdict == "spam", report.suspected)


__all__ = ["MailContext", "Screened", "known_domains", "own_domains", "screen"]
