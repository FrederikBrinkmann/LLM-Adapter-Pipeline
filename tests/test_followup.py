"""Nachfrage-Mails gehen nur an den Absender des Vorgangs, begrenzt und ohne Mail-Text im Protokoll."""
from __future__ import annotations

import hashlib

import pytest
from sqlmodel import select

from backend.app.config import settings
from backend.app.db import AuditLog, Job, UseCase, get_session
from backend.app.routes import followup


@pytest.fixture
def smtp(monkeypatch):
    for name, value in {"smtp_host": "smtp.example.org", "smtp_user": "u", "smtp_password": "p",
                        "smtp_from_email": "lab@example.org"}.items():
        monkeypatch.setattr(settings, name, value)
    sent = []
    monkeypatch.setattr(followup, "_send_smtp", sent.append)
    return sent


def _job(seeded, sender: str | None = "kunde@example.org") -> int:
    with get_session() as session:
        use_case = session.exec(select(UseCase).where(UseCase.tenant_id == seeded.tenant_id)).first()
        job = Job(tenant_id=seeded.tenant_id, use_case_id=use_case.id, use_case_version=use_case.current_version,
                  sender_email=sender, input_text="Hallo", model_id="mock", missing_fields=["x"])
        session.add(job)
        session.commit()
        return job.id


def test_followup_goes_only_to_the_sender(client, seeded, admin_headers, smtp):
    job_id = _job(seeded)
    url = f"/jobs/{job_id}/followup/send"
    other = client.post(url, headers=admin_headers, json={"confirm": True, "recipient_email": "opfer@example.net",
                                                           "subject": "Hi", "body": "Spam"})
    assert other.status_code == 422 and other.json()["detail"]["code"] == "recipient_mismatch"
    assert smtp == []
    ok = client.post(url, headers=admin_headers, json={"confirm": True, "subject": "Rückfrage", "body": "Geheimer Text"})
    assert ok.status_code == 200, ok.text
    assert smtp[0]["To"] == "kunde@example.org"
    same = client.post(url, headers=admin_headers, json={"confirm": True, "recipient_email": "KUNDE@example.org",
                                                          "subject": "Rückfrage", "body": "Noch mal"})
    assert same.status_code == 200 and smtp[1]["To"] == "kunde@example.org"
    with get_session() as session:
        entry = session.exec(select(AuditLog).where(AuditLog.action == "followup.sent")).first()
    assert entry.details == {"body_sha256": hashlib.sha256("Geheimer Text".encode()).hexdigest(), "body_chars": 13,
                             "ai_generated": False}
    assert "Geheimer" not in str(entry.details) and "kunde@" not in str(entry.details)


def test_followup_without_sender_and_bad_input(client, seeded, admin_headers, smtp):
    no_sender = client.post(f"/jobs/{_job(seeded, None)}/followup/send", headers=admin_headers,
                            json={"confirm": True, "subject": "a", "body": "b"})
    assert no_sender.status_code == 409
    url = f"/jobs/{_job(seeded)}/followup/send"
    assert client.post(url, headers=admin_headers, json={"confirm": True, "subject": "a\nBcc: x@y.z", "body": "b"}).status_code == 422
    assert client.post(url, headers=admin_headers, json={"confirm": True, "subject": "a" * 201, "body": "b"}).status_code == 422
    assert client.post(url, headers=admin_headers, json={"confirm": True, "subject": "a", "body": "b" * 20_001}).status_code == 422
    assert smtp == []


def test_followup_rate_limit(client, seeded, admin_headers, smtp, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_followups_per_minute", 2)
    url = f"/jobs/{_job(seeded)}/followup/send"
    codes = [client.post(url, headers=admin_headers, json={"confirm": True, "subject": "a", "body": "b"}).status_code
             for _ in range(3)]
    assert codes == [200, 200, 429] and len(smtp) == 2


def test_followup_needs_confirmation_and_the_mail_gate(client, seeded, admin_headers, smtp, monkeypatch):
    url = f"/jobs/{_job(seeded)}/followup/send"
    missing = client.post(url, headers=admin_headers, json={"subject": "a", "body": "b"})
    assert missing.status_code == 422 and missing.json()["detail"]["code"] == "confirm_required"
    monkeypatch.setattr(settings, "mail_tenant_ids", [])
    gated = client.post(url, headers=admin_headers, json={"confirm": True, "subject": "a", "body": "b"})
    assert gated.status_code == 403 and gated.json()["detail"]["code"] == "mail_not_enabled"
    assert smtp == []


def test_ai_drafts_are_marked_machine_readably(client, seeded, admin_headers, smtp):
    url = f"/jobs/{_job(seeded)}/followup/send"
    ok = client.post(url, headers=admin_headers, json={"confirm": True, "subject": "Rückfrage", "body": "Bitte Angaben",
                                                       "generated_by": "gpt-5.2"})
    assert ok.status_code == 200, ok.text
    message = smtp[0]
    assert message["X-RAUM5-AI-Assisted"] == "draft-generated; model=gpt-5.2; human-approved=true"
    assert message["Auto-Submitted"] == "no"
    assert "KI-Unterstützung" not in message.get_content()  # sichtbarer Hinweis nur auf Wunsch
    with get_session() as session:
        entry = session.exec(select(AuditLog).where(AuditLog.action == "followup.sent")
                             .order_by(AuditLog.id.desc())).first()
    assert entry.details["ai_generated"] is True and entry.details["model"] == "gpt-5.2"

    # Vorlage: keine Kennzeichnung; Header abschaltbar, Fußzeile zuschaltbar; Angabe nicht als Header-Einschleusung
    client.post(url, headers=admin_headers, json={"confirm": True, "subject": "R", "body": "B", "generated_by": "vorlage"})
    assert smtp[1]["X-RAUM5-AI-Assisted"] is None
    client.patch("/tenant/settings", headers=admin_headers, json={"ai_header": False, "ai_footer": True})
    try:
        client.post(url, headers=admin_headers, json={"confirm": True, "subject": "R", "body": "B", "generated_by": "mock"})
        assert smtp[2]["X-RAUM5-AI-Assisted"] is None and "Mit KI-Unterstützung erstellt" in smtp[2].get_content()
        client.post(url, headers=admin_headers,
                    json={"confirm": True, "subject": "R", "body": "B", "generated_by": "x\r\nBcc: a@b.c"})
        assert smtp[3]["Bcc"] is None and "KI-Unterstützung" not in smtp[3].get_content()
    finally:
        client.patch("/tenant/settings", headers=admin_headers, json={"ai_header": True, "ai_footer": False})
