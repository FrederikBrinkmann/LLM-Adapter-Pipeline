"""Abruf über die Kanäle: Vorgänge entstehen, der Cursor rückt weiter, das Postfach bleibt unverändert."""
from __future__ import annotations

import json

import pytest
from sqlmodel import select

from backend.app.channels import IMAP_FAILED, imap as imap_channel, pop3 as pop3_channel
from backend.app.config import settings
from backend.app.db import Job, Mailbox, UseCase, get_session
from backend.app.security import encrypt_secret
from backend.app.services.mail import is_synthetic_message_id, poll_mailbox

from .fake_mail import FakeImap, FakePop3, mail

SECRET = "postfach-passwort-123"


@pytest.fixture
def fake_imap(monkeypatch):
    fake = FakeImap({1: mail(1, days_ago=30), 2: mail(2, days_ago=1, attachment=True), 3: mail(3)},
                    days_ago={1: 30, 2: 1, 3: 0})
    monkeypatch.setattr(imap_channel, "open_imap", fake)
    return fake


def make_mailbox(seeded, **fields) -> int:
    with get_session() as session:
        use_case = session.exec(select(UseCase).where(UseCase.slug == "kundenservice")).first()
        values = {"name": "Posteo", "host": "posteo.de", "port": 993, "username": "ich@posteo.de", **fields}
        mailbox = Mailbox(tenant_id=seeded.tenant_id, password_encrypted=encrypt_secret(SECRET),
                          use_case_id=use_case.id, **values)
        session.add(mailbox)
        session.commit()
        return mailbox.id


def poll(mailbox_id: int) -> tuple[int, Mailbox]:
    with get_session() as session:
        mailbox = session.get(Mailbox, mailbox_id)
        created = poll_mailbox(session, mailbox)
        session.refresh(mailbox)
        return created, mailbox


def jobs_of(mailbox_id: int) -> list[Job]:
    with get_session() as session:
        return list(session.exec(select(Job).where(Job.mailbox_id == mailbox_id).order_by(Job.id)).all())


def test_imap_poll_creates_jobs_and_never_changes_the_mailbox(seeded, fake_imap):
    mailbox_id = make_mailbox(seeded)
    created, mailbox = poll(mailbox_id)
    assert created == 2 and mailbox.last_error is None and mailbox.last_polled_at is not None
    assert mailbox.sync_cursor == {"uidvalidity": 7, "last_uid": 3}
    assert fake_imap.config.password == SECRET and fake_imap.config.tls == "ssl"
    jobs = jobs_of(mailbox_id)
    assert [j.subject for j in jobs] == ["Anfrage 2", "Anfrage 3"]
    assert jobs[0].attachments == [{"name": "rechnung.pdf", "type": "application/pdf", "size": 15}]
    assert "PDF" not in jobs[0].input_text and "geheim" not in jobs[0].input_text  # Anhang geht nicht ans Modell
    # Neue Mail, dann neue UIDVALIDITY: keine Duplikate
    fake_imap.messages[4] = mail(4)
    assert poll(mailbox_id)[0] == 1
    fake_imap.uidvalidity = 8
    fake_imap.messages = {20: mail(2), 21: mail(3), 22: mail(4)}
    fake_imap.days_ago = {}
    created, mailbox = poll(mailbox_id)
    assert created == 0 and mailbox.sync_cursor == {"uidvalidity": 8, "last_uid": 22}
    assert len(jobs_of(mailbox_id)) == 3
    assert fake_imap.mutating_commands() == []
    assert all(c[0] != "SELECT" for c in fake_imap.commands)


def test_mail_without_message_id_is_deduplicated_by_content(seeded, monkeypatch):
    fake = FakeImap({1: mail(1, message_id="")})
    monkeypatch.setattr(imap_channel, "open_imap", fake)
    mailbox_id = make_mailbox(seeded)
    assert poll(mailbox_id)[0] == 1
    fake.uidvalidity = 9  # gleicher Inhalt unter neuer UID
    fake.messages = {5: mail(1, message_id="")}
    assert poll(mailbox_id)[0] == 0
    job = jobs_of(mailbox_id)[0]
    assert is_synthetic_message_id(job.message_id)


def test_login_failure_keeps_cursor_and_hides_details(seeded, monkeypatch):
    fake = FakeImap({1: mail(1)}, login_error=f"NO [AUTHENTICATIONFAILED] {SECRET}")
    monkeypatch.setattr(imap_channel, "open_imap", fake)
    mailbox_id = make_mailbox(seeded, sync_cursor={"uidvalidity": 7, "last_uid": 1})
    created, mailbox = poll(mailbox_id)
    assert created == 0 and mailbox.last_error == IMAP_FAILED
    assert mailbox.sync_cursor == {"uidvalidity": 7, "last_uid": 1}
    assert SECRET not in (mailbox.last_error or "")


def test_limits_size_and_daily_quota(seeded, monkeypatch):
    fake = FakeImap({1: mail(1, body="x" * 4000), 2: mail(2), 3: mail(3)})
    monkeypatch.setattr(imap_channel, "open_imap", fake)
    mailbox_id = make_mailbox(seeded, max_message_bytes=2000, max_messages_per_poll=2)
    created, mailbox = poll(mailbox_id)
    assert created == 1 and "übersprungen" in mailbox.last_error and mailbox.sync_cursor["last_uid"] == 2
    monkeypatch.setattr(settings, "max_jobs_per_day", 1)
    created, mailbox = poll(mailbox_id)
    assert created == 0 and "Tageslimit" in mailbox.last_error
    assert mailbox.sync_cursor["last_uid"] == 2  # Mail 3 kommt, sobald wieder Platz ist


def test_pop3_poll_creates_jobs_without_deleting(seeded, monkeypatch):
    fake = FakePop3([("u1", mail(1), 20), ("u2", mail(2), 1)])
    monkeypatch.setattr(pop3_channel, "open_pop3", fake)
    mailbox_id = make_mailbox(seeded, protocol="pop3", port=995)
    created, mailbox = poll(mailbox_id)
    assert created == 1 and mailbox.last_error is None and len(mailbox.sync_cursor["seen"]) == 2
    assert poll(mailbox_id)[0] == 0
    assert not any(c.startswith("DELE") for c in fake.commands)
    assert fake.commands.count("QUIT") == 2


def test_poll_writes_monitoring_event(seeded, fake_imap, tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "monitoring_events_dir", str(tmp_path))
    poll(make_mailbox(seeded))
    lines = (tmp_path / "worker" / "events.log").read_text().splitlines()
    assert [json.loads(line) for line in lines] == [
        {"v": 2, "event": "mail_poll", "outcome": "ok", "protocol": "imap", "imported": 2}]
