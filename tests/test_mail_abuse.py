"""Schutz gegen Missbrauch der Postfach-Anbindung: Anzahl je Mandant, Grenzen für Verbindungstests,
Sperre je Zielserver, Pause nach Fehlversuchen, bestätigte E-Mail-Adresse, Protokoll."""
from __future__ import annotations

import pytest
from fastapi import HTTPException
from sqlmodel import select

from backend.app.channels import imap as imap_channel
from backend.app.config import settings
from backend.app.db import AuditLog, Mailbox, Role, get_session
from backend.app.services import mail_guard
from backend.app.services.mail import poll_mailbox

from .fake_mail import FakeImap, mail
from .helpers import add_member, bearer, make_user, new_tenant, tenant_by_slug


def body(use_case: int, **extra) -> dict:
    return {"name": "Posteo", "host": "posteo.de", "username": "ich@posteo.de", "password": "geheim-123",
            "use_case_id": use_case, **extra}


@pytest.fixture
def use_case(client, admin_headers) -> int:
    return client.get("/usecases", headers=admin_headers).json()[0]["id"]


def test_max_mailboxes_per_tenant(client, admin_headers, use_case, monkeypatch):
    monkeypatch.setattr(settings, "max_mailboxes", 2)
    for n in range(2):
        assert client.post("/mailboxes", headers=admin_headers, json=body(use_case, name=f"Postfach {n}")).status_code == 201
    third = client.post("/mailboxes", headers=admin_headers, json=body(use_case, name="Drei"))
    assert third.status_code == 429 or third.status_code == 409
    assert "höchstens 2 Postfächer" in third.text


def test_sandbox_tenants_get_one_mailbox(monkeypatch):
    from backend.app.services.limits import limit_for

    sandbox = new_tenant("sandbox-test", sandbox=True)
    regular = new_tenant("firma-test")
    assert limit_for(sandbox, "max_mailboxes") == settings.max_mailboxes_sandbox == 1
    assert limit_for(regular, "max_mailboxes") == settings.max_mailboxes == 3


def _failing_imap(monkeypatch):
    fake = FakeImap({1: mail(1)}, login_error="AUTHENTICATIONFAILED")
    monkeypatch.setattr(imap_channel, "open_imap", fake)
    return fake


def test_connection_tests_limited_per_tenant_per_hour(client, admin_headers, use_case, monkeypatch):
    monkeypatch.setattr(imap_channel, "open_imap", FakeImap({1: mail(1)}))
    monkeypatch.setattr(settings, "mailbox_tests_per_hour", 2)
    mailbox_id = client.post("/mailboxes", headers=admin_headers, json=body(use_case)).json()["id"]
    for _ in range(2):
        assert client.post(f"/mailboxes/{mailbox_id}/test", headers=admin_headers).json()["ok"]
    blocked = client.post(f"/mailboxes/{mailbox_id}/test", headers=admin_headers)
    assert blocked.status_code == 429 and blocked.json()["detail"]["code"] == "mailbox_tests_exhausted"


def test_auth_failures_per_target_host_across_tenants(client, admin_headers, use_case, monkeypatch):
    _failing_imap(monkeypatch)
    monkeypatch.setattr(settings, "mail_auth_failures_per_host_per_day", 3)
    monkeypatch.setattr(settings, "mailbox_tests_per_hour", 100)
    mailbox_id = client.post("/mailboxes", headers=admin_headers, json=body(use_case)).json()["id"]
    for _ in range(3):
        result = client.post(f"/mailboxes/{mailbox_id}/test", headers=admin_headers).json()
        assert result["ok"] is False and "_auth_failed" not in result  # Meldung bleibt allgemein
    blocked = client.post(f"/mailboxes/{mailbox_id}/test", headers=admin_headers)
    assert blocked.status_code == 429 and blocked.json()["detail"]["code"] == "mail_host_blocked"
    # Ein anderer Mandant probiert denselben Server: ebenfalls gesperrt
    other = new_tenant("anderer-mandant")
    with get_session() as session:
        foreign = Mailbox(tenant_id=other.id, name="Fremd", host="POSTEO.de", username="x@posteo.de",
                          use_case_id=use_case)
        with pytest.raises(HTTPException) as caught:
            mail_guard.check_test_allowed(session, foreign)
        assert caught.value.status_code == 429
    # Auch der Abruf fragt den Server nicht mehr an
    with get_session() as session:
        box = session.get(Mailbox, mailbox_id)
        assert poll_mailbox(session, box) == 0 and box.last_error == mail_guard.HOST_BLOCKED
    # Im Speicher stehen weder Benutzername noch Passwort
    with get_session() as session:
        from backend.app.db import MailConnectionAttempt

        rows = session.exec(select(MailConnectionAttempt)).all()
        assert rows and all(r.host == "posteo.de" for r in rows)


def test_mailbox_pauses_after_consecutive_auth_failures(client, admin_headers, use_case, monkeypatch):
    fake = _failing_imap(monkeypatch)
    monkeypatch.setattr(settings, "mail_auth_failures_per_host_per_day", 100)
    mailbox_id = client.post("/mailboxes", headers=admin_headers, json=body(use_case)).json()["id"]
    with get_session() as session:
        for attempt in range(3):
            box = session.get(Mailbox, mailbox_id)
            poll_mailbox(session, box)
        box = session.get(Mailbox, mailbox_id)
        assert box.active is False and box.auth_failures == 3
        assert "Passwort neu eingeben" in box.last_error
    out = client.get(f"/mailboxes/{mailbox_id}", headers=admin_headers).json()
    assert out["paused_for_auth"] is True and out["active"] is False
    # Ohne neues Passwort lässt es sich nicht wieder einschalten
    refused = client.patch(f"/mailboxes/{mailbox_id}", headers=admin_headers, json={"active": True})
    assert refused.status_code == 422 and refused.json()["detail"]["code"] == "password_required"
    fake.login_error = None
    resumed = client.patch(f"/mailboxes/{mailbox_id}", headers=admin_headers, json={"password": "neues-passwort"})
    assert resumed.status_code == 200
    assert resumed.json()["active"] is True and resumed.json()["paused_for_auth"] is False
    with get_session() as session:
        paused = session.exec(select(AuditLog).where(AuditLog.action == "mailbox.paused")).one()
        assert paused.details == {"reason": "auth_failures", "count": 3}


def test_successful_poll_resets_failure_count(client, admin_headers, use_case, monkeypatch):
    fake = _failing_imap(monkeypatch)
    mailbox_id = client.post("/mailboxes", headers=admin_headers, json=body(use_case)).json()["id"]
    with get_session() as session:
        poll_mailbox(session, session.get(Mailbox, mailbox_id))
        assert session.get(Mailbox, mailbox_id).auth_failures == 1
        fake.login_error = None
        poll_mailbox(session, session.get(Mailbox, mailbox_id))
        assert session.get(Mailbox, mailbox_id).auth_failures == 0


def test_verified_email_required_for_oidc_users(client, seeded, monkeypatch):
    tenant = tenant_by_slug("demo")
    user = make_user("neu@kunde.example", issuer="https://login.example/realms/kunden", sub="neu-1",
                     terms=settings.terms_version)
    add_member(user, tenant.id, Role.ADMIN)
    headers = bearer(user, "demo")
    use_case = client.get("/usecases", headers=headers).json()[0]["id"]
    refused = client.post("/mailboxes", headers=headers, json=body(use_case))
    assert refused.status_code == 403 and refused.json()["detail"]["code"] == "email_not_verified"
    # Die Oberfläche sagt es vorher: Anlegen gesperrt, mit Grund
    options = client.get("/mailboxes/options", headers=headers).json()
    assert options["enabled"] is True and "E-Mail-Adresse bestätigen" in options["create_blocked"]
    monkeypatch.setattr(settings, "mail_require_verified_email", False)
    assert client.post("/mailboxes", headers=headers, json=body(use_case)).status_code == 201
    monkeypatch.setattr(settings, "mail_require_verified_email", True)
    with get_session() as session:
        from backend.app.db import User

        stored = session.get(User, user.id)
        stored.email_verified = True
        session.add(stored)
        session.commit()
    assert client.post("/mailboxes", headers=headers, json=body(use_case, name="Zweites")).status_code == 201
    assert client.get("/mailboxes/options", headers=headers).json()["create_blocked"] is None


def test_create_and_test_are_audited_without_secrets(client, admin_headers, use_case, monkeypatch):
    monkeypatch.setattr(imap_channel, "open_imap", FakeImap({1: mail(1)}))
    mailbox_id = client.post("/mailboxes", headers=admin_headers, json=body(use_case)).json()["id"]
    client.post(f"/mailboxes/{mailbox_id}/test", headers=admin_headers)
    with get_session() as session:
        actions = {e.action: e for e in session.exec(select(AuditLog)).all()}
    assert {"mailbox.created", "mailbox.tested"} <= set(actions)
    assert actions["mailbox.tested"].details == {"host": "posteo.de", "ok": True, "auth_failed": False, "smtp_ok": None}
    assert all("geheim-123" not in str(e.details) for e in actions.values())
