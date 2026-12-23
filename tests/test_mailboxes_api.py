"""Postfach-API: Validierung, Passwörter nur schreibbar, Verbindungstest nur lesend, Mandantentrennung."""
from __future__ import annotations

import logging

import pytest
from sqlmodel import select

from backend.app.channels import imap as imap_channel, smtp as smtp_channel
from backend.app.config import settings
from backend.app.db import AuditLog, Job, Mailbox, Role, get_session

from .fake_mail import FakeImap, FakeSmtp, mail
from .helpers import add_member, bearer, make_user, new_tenant

SECRET = "imap-geheimnis-4711"
SMTP_SECRET = "smtp-geheimnis-0815"


def posteo(use_case_id: int, **extra) -> dict:
    return {"name": "Posteo", "protocol": "imap", "host": "posteo.de", "port": 993, "tls_mode": "ssl",
            "username": "ich@posteo.de", "password": SECRET, "use_case_id": use_case_id, **extra}


@pytest.fixture
def use_case_id(client, admin_headers) -> int:
    return client.get("/usecases", headers=admin_headers).json()[0]["id"]


def test_create_returns_no_password_and_defaults_to_read_only(client, admin_headers, use_case_id, caplog):
    caplog.set_level(logging.DEBUG)
    response = client.post("/mailboxes", headers=admin_headers, json=posteo(use_case_id))
    assert response.status_code == 201, response.text
    created = response.json()
    assert created["access_mode"] == "read_only" and created["password_set"] is True
    assert created["smtp_password_set"] is False and created["initial_sync_days"] == 7
    listed = client.get("/mailboxes", headers=admin_headers)
    one = client.get(f"/mailboxes/{created['id']}", headers=admin_headers)
    for text in (response.text, listed.text, one.text):
        assert SECRET not in text and "password_encrypted" not in text
    with get_session() as session:
        entries = session.exec(select(AuditLog).where(AuditLog.action.startswith("mailbox."))).all()
        stored = session.get(Mailbox, created["id"]).password_encrypted
    assert SECRET not in str([e.details for e in entries]) and SECRET not in stored
    assert SECRET not in caplog.text


def test_old_field_names_still_accepted(client, admin_headers, use_case_id):
    body = {"name": "Alt", "imap_host": "imap.example.org", "imap_port": 993, "username": "u", "password": "p",
            "use_case_id": use_case_id}
    created = client.post("/mailboxes", headers=admin_headers, json=body).json()
    assert created["host"] == "imap.example.org" and created["protocol"] == "imap"


@pytest.mark.parametrize("extra,code", [
    ({"tls_mode": "none"}, None),
    ({"tls_mode": "plain"}, None),
    ({"protocol": "pop3", "port": 995, "access_mode": "drafts"}, "drafts_need_imap"),
    ({"access_mode": "send_with_approval"}, "smtp_required"),
    ({"access_mode": "send_with_approval", "smtp_host": "posteo.de", "from_email": "kein-mail"}, "invalid_from"),
    ({"folder": "INBOX\r\nA1 STORE 1 +FLAGS (\\Deleted)"}, "invalid"),
    ({"model_id": "gibt-es-nicht"}, "unknown_model"),
    ({"smtp_host": "smtp.posteo.de/pfad"}, "blocked_target"),
    ({"initial_sync_days": 365}, None),
    ({"max_message_bytes": 100_000_000}, None),
])
def test_invalid_configurations_are_rejected(client, admin_headers, use_case_id, extra, code):
    response = client.post("/mailboxes", headers=admin_headers, json=posteo(use_case_id, **extra))
    assert response.status_code == 422, response.text
    if code:
        assert response.json()["detail"]["code"] == code


def test_private_hosts_need_the_allow_setting(client, admin_headers, use_case_id, monkeypatch):
    monkeypatch.setattr(settings, "allow_private_targets", False)
    for host in ("localhost", "mail.internal", "127.0.0.1", "10.0.0.5"):
        response = client.post("/mailboxes", headers=admin_headers, json=posteo(use_case_id, host=host))
        assert response.status_code == 422 and response.json()["detail"]["code"] == "blocked_target", host
    monkeypatch.setattr(settings, "allow_private_targets", True)
    assert client.post("/mailboxes", headers=admin_headers, json=posteo(use_case_id, host="localhost")).status_code == 201


def test_update_keeps_or_clears_passwords_and_resets_cursor(client, admin_headers, use_case_id):
    created = client.post("/mailboxes", headers=admin_headers, json=posteo(
        use_case_id, access_mode="send_with_approval", smtp_host="posteo.de", smtp_port=587, smtp_tls_mode="starttls",
        smtp_password=SMTP_SECRET, from_email="ich@posteo.de", from_name="Ich")).json()
    assert created["smtp_password_set"] is True and created["smtp_tls_mode"] == "starttls"
    url = f"/mailboxes/{created['id']}"
    with get_session() as session:
        mailbox = session.get(Mailbox, created["id"])
        mailbox.sync_cursor = {"uidvalidity": 1, "last_uid": 5}
        session.add(mailbox)
        session.commit()
    kept = client.patch(url, headers=admin_headers, json={"password": "", "name": "Posteo privat"}).json()
    assert kept["password_set"] is True and kept["smtp_password_set"] is True and kept["synced"] is True
    cleared = client.patch(url, headers=admin_headers, json={"smtp_password": "", "folder": "Kunden"}).json()
    assert cleared["smtp_password_set"] is False and cleared["synced"] is False
    downgrade = client.patch(url, headers=admin_headers, json={"access_mode": "read_only", "from_email": None}).json()
    assert downgrade["access_mode"] == "read_only" and downgrade["from_email"] is None
    assert client.patch(url, headers=admin_headers, json={"access_mode": "send_with_approval"}).status_code == 422
    with get_session() as session:
        entry = session.exec(select(AuditLog).where(AuditLog.action == "mailbox.updated")
                             .order_by(AuditLog.id.desc())).first()
    assert entry.details == {"fields": ["access_mode", "from_email"], "access_mode": "read_only"}


def test_delete_keeps_jobs(client, admin_headers, use_case_id, seeded):
    created = client.post("/mailboxes", headers=admin_headers, json=posteo(use_case_id)).json()
    with get_session() as session:
        job = Job(tenant_id=seeded.tenant_id, use_case_id=use_case_id, use_case_version=1, mailbox_id=created["id"],
                  input_text="Hallo", model_id="mock", message_id="<x@example.org>")
        session.add(job)
        session.commit()
        job_id = job.id
    assert client.delete(f"/mailboxes/{created['id']}", headers=admin_headers).status_code == 204
    assert client.get(f"/mailboxes/{created['id']}", headers=admin_headers).status_code == 404
    with get_session() as session:
        assert session.get(Job, job_id).mailbox_id is None
        assert session.exec(select(AuditLog).where(AuditLog.action == "mailbox.deleted")).first() is not None


def test_connection_test_is_read_only_and_reports_folders(client, admin_headers, use_case_id, monkeypatch):
    fake_imap = FakeImap({1: mail(1), 2: mail(2)})
    fake_smtp = FakeSmtp()
    monkeypatch.setattr(imap_channel, "open_imap", fake_imap)
    monkeypatch.setattr(smtp_channel, "open_smtp", fake_smtp)
    created = client.post("/mailboxes", headers=admin_headers, json=posteo(
        use_case_id, access_mode="send_with_approval", smtp_host="posteo.de", from_email="ich@posteo.de")).json()
    result = client.post(f"/mailboxes/{created['id']}/test", headers=admin_headers).json()
    assert result == {"ok": True, "tls": None, "messages": 2, "folders": ["INBOX", "Drafts", "Sent"],
                      "drafts_folder": "Drafts", "sent_folder": "Sent", "smtp": {"ok": True, "tls": None}}
    assert fake_imap.mutating_commands() == [] and fake_smtp.sent == []
    assert fake_smtp.config.username == "ich@posteo.de" and fake_smtp.config.password == SECRET  # wie Eingang
    fake_imap.login_error = f"[AUTHENTICATIONFAILED] {SECRET}"
    failed = client.post(f"/mailboxes/{created['id']}/test", headers=admin_headers)
    assert failed.json() == {"ok": False, "error": "Verbindung oder Anmeldung am IMAP-Server fehlgeschlagen"}
    assert SECRET not in failed.text


def test_connection_test_is_rate_limited(client, admin_headers, use_case_id, monkeypatch):
    monkeypatch.setattr(imap_channel, "open_imap", FakeImap())
    monkeypatch.setattr(settings, "rate_limit_mailbox_tests_per_minute", 2)
    created = client.post("/mailboxes", headers=admin_headers, json=posteo(use_case_id)).json()
    codes = [client.post(f"/mailboxes/{created['id']}/test", headers=admin_headers).status_code for _ in range(3)]
    assert codes == [200, 200, 429]


def test_reviewers_cannot_manage_mailboxes(client, seeded, admin_headers, use_case_id):
    created = client.post("/mailboxes", headers=admin_headers, json=posteo(use_case_id)).json()
    reviewer = make_user("pruefer@example.org")
    add_member(reviewer, seeded.tenant_id, Role.REVIEWER)
    headers = bearer(reviewer, "demo")
    assert client.get("/mailboxes", headers=headers).status_code == 403
    assert client.post(f"/mailboxes/{created['id']}/test", headers=headers).status_code == 403
    assert client.delete(f"/mailboxes/{created['id']}", headers=headers).status_code == 403


def test_tenant_isolation(client, admin_headers, use_case_id, monkeypatch):
    fake = FakeImap()
    monkeypatch.setattr(imap_channel, "open_imap", fake)
    created = client.post("/mailboxes", headers=admin_headers, json=posteo(use_case_id)).json()
    other = new_tenant("anderer")
    admin_b = make_user("admin@anderer.example")
    add_member(admin_b, other.id, Role.ADMIN)
    headers_b = bearer(admin_b, "anderer")
    assert client.get("/mailboxes", headers=headers_b).json() == []
    url = f"/mailboxes/{created['id']}"
    assert client.get(url, headers=headers_b).status_code == 404
    assert client.patch(url, headers=headers_b, json={"name": "Übernommen"}).status_code == 404
    assert client.post(f"{url}/test", headers=headers_b).status_code == 404
    assert client.delete(url, headers=headers_b).status_code == 404
    assert fake.commands == []  # nie mit den Zugangsdaten von A verbunden
    # Ein Postfach von B kann keinen Use-Case von A verwenden
    response = client.post("/mailboxes", headers=headers_b, json=posteo(use_case_id))
    assert response.status_code == 404
    assert client.get(url, headers=admin_headers).json()["name"] == "Posteo"


def test_write_modes_need_to_be_enabled(client, admin_headers, use_case_id, monkeypatch):
    smtp = {"smtp_host": "posteo.de", "from_email": "ich@posteo.de"}
    send = client.post("/mailboxes", headers=admin_headers,
                       json=posteo(use_case_id, access_mode="send_with_approval", **smtp)).json()
    monkeypatch.setattr(settings, "mail_access_modes", ["read_only"])
    assert client.get("/mailboxes/options", headers=admin_headers).json() == {"access_modes": ["read_only"], "enabled": True,
                                                                               "message": None, "create_blocked": None}
    for mode in ("drafts", "send_with_approval"):
        response = client.post("/mailboxes", headers=admin_headers, json=posteo(use_case_id, access_mode=mode, **smtp))
        assert response.status_code == 422 and response.json()["detail"]["code"] == "mode_disabled"
    read_only = client.post("/mailboxes", headers=admin_headers, json=posteo(use_case_id, name="Nur lesen")).json()
    changed = client.patch(f"/mailboxes/{read_only['id']}", headers=admin_headers, json={"access_mode": "drafts"})
    assert changed.json()["detail"]["code"] == "mode_disabled"
    # Ein schon gespeicherter Modus bleibt bearbeitbar, wirkt aber nicht (siehe test_replies)
    renamed = client.patch(f"/mailboxes/{send['id']}", headers=admin_headers, json={"name": "Umbenannt"})
    assert renamed.status_code == 200 and renamed.json()["access_mode"] == "send_with_approval"
