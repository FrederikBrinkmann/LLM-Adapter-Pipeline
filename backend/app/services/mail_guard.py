"""Schutz gegen Missbrauch der Postfach-Anbindung (für alle Mandanten).

- Verbindungstests: höchstens LLM_PIPELINE_MAILBOX_TESTS_PER_HOUR je Mandant und Stunde.
- Fehlgeschlagene Anmeldungen je Zielserver über alle Mandanten: ab
  LLM_PIPELINE_MAIL_AUTH_FAILURES_PER_HOST_PER_DAY in 24 Stunden keine Tests und kein Abruf mehr für
  diesen Server. So lässt sich dieser Dienst nicht zum Durchprobieren fremder Zugangsdaten nutzen.
- Beim Abruf: nach LLM_PIPELINE_MAIL_AUTH_FAILURES_BEFORE_PAUSE Fehlversuchen in Folge pausiert das
  Postfach, bis jemand das Passwort neu eingibt.

Gespeichert werden nur Server, Mandant, Art und Ergebnis, nie Benutzername oder Passwort.
"""
from __future__ import annotations

from datetime import timedelta

from fastapi import HTTPException, status
from sqlalchemy import func
from sqlmodel import Session, select

from ..audit import audit
from ..config import settings
from ..db import MailConnectionAttempt, Mailbox, utcnow

PAUSED_MESSAGE = ("Postfach pausiert: Die Anmeldung ist {n}-mal in Folge fehlgeschlagen. Bitte das Passwort neu "
                  "eingeben, danach wird wieder abgerufen.")
HOST_BLOCKED = ("Zu viele fehlgeschlagene Anmeldungen an diesem Server. Weitere Versuche sind für 24 Stunden "
                "gesperrt.")
TESTS_EXHAUSTED = "Zu viele Verbindungstests. Bitte in einer Stunde erneut versuchen."


def hosts_of(mailbox: Mailbox) -> list[str]:
    hosts = [mailbox.host.lower()]
    if mailbox.smtp_host and mailbox.smtp_host.lower() not in hosts:
        hosts.append(mailbox.smtp_host.lower())
    return hosts


def _count(session: Session, *conditions) -> int:
    return session.exec(select(func.count()).select_from(MailConnectionAttempt).where(*conditions)).one()


def host_blocked(session: Session, host: str) -> bool:
    limit = settings.mail_auth_failures_per_host_per_day
    if limit <= 0:
        return False
    since = utcnow() - timedelta(days=1)
    return _count(session, MailConnectionAttempt.host == host.lower(), MailConnectionAttempt.auth_failed == True,  # noqa: E712
                  MailConnectionAttempt.created_at >= since) >= limit


def check_test_allowed(session: Session, mailbox: Mailbox) -> None:
    """Vor einem Verbindungstest: Grenze je Mandant und Stunde, Sperre je Zielserver."""
    since = utcnow() - timedelta(hours=1)
    used = _count(session, MailConnectionAttempt.tenant_id == mailbox.tenant_id, MailConnectionAttempt.kind == "test",
                  MailConnectionAttempt.created_at >= since)
    if settings.mailbox_tests_per_hour > 0 and used >= settings.mailbox_tests_per_hour:
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, {"code": "mailbox_tests_exhausted",
                                                                 "message": TESTS_EXHAUSTED},
                            headers={"Retry-After": "3600"})
    if any(host_blocked(session, host) for host in hosts_of(mailbox)):
        raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, {"code": "mail_host_blocked", "message": HOST_BLOCKED},
                            headers={"Retry-After": "86400"})


def record(session: Session, mailbox: Mailbox, kind: str, *, auth_failed: bool, host: str | None = None) -> None:
    session.add(MailConnectionAttempt(tenant_id=mailbox.tenant_id, host=(host or mailbox.host).lower(), kind=kind,
                                      auth_failed=auth_failed))


def after_poll(session: Session, mailbox: Mailbox, *, auth_failed: bool) -> bool:
    """Zählt Fehlversuche beim Abruf. Liefert True, wenn das Postfach jetzt pausiert wurde."""
    if not auth_failed:
        mailbox.auth_failures = 0
        return False
    record(session, mailbox, "poll", auth_failed=True)
    mailbox.auth_failures += 1
    limit = settings.mail_auth_failures_before_pause
    if limit > 0 and mailbox.auth_failures >= limit and mailbox.active:
        mailbox.active = False
        mailbox.last_error = PAUSED_MESSAGE.format(n=mailbox.auth_failures)
        audit(session, "mailbox.paused", tenant_id=mailbox.tenant_id, target_type="mailbox", target_id=mailbox.id,
              details={"reason": "auth_failures", "count": mailbox.auth_failures}, commit=False)
        return True
    return False


def paused_for_auth(mailbox: Mailbox) -> bool:
    limit = settings.mail_auth_failures_before_pause
    return limit > 0 and mailbox.auth_failures >= limit


__all__ = ["HOST_BLOCKED", "PAUSED_MESSAGE", "after_poll", "check_test_allowed", "host_blocked", "hosts_of",
           "paused_for_auth", "record"]
