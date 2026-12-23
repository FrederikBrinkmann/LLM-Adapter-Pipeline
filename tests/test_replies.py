"""Ganzer Ablauf im Prozess: Postfach (nachgebaut) -> Vorgang -> Modell (Mock) -> Antwortentwurf ->
Ablage im Entwurfsordner bzw. Versand über SMTP. Im Modus read_only bleibt das Postfach unverändert."""
from __future__ import annotations

import email
import hashlib
import json

import pytest
from sqlmodel import select

from backend.app.channels import imap as imap_channel, pop3 as pop3_channel, smtp as smtp_channel
from backend.app.config import settings
from backend.app.db import AuditLog, Job, Mailbox, Role, get_session
from backend.app.llm.base import LLMResult
from backend.app.routes import followup
from backend.app.services import replies as replies_service
from backend.app.services.mail import poll_mailbox

from .fake_mail import FakeImap, FakePop3, FakeSmtp, mail
from .helpers import add_member, bearer, make_user, new_tenant
from .test_api import run_worker_until_idle

SENDER = "kundin@example.org"
BODY = "Guten Tag,\n\nhier ist unsere geprüfte Antwort mit vertraulichem Inhalt.\n\nGrüße"


@pytest.fixture
def fakes(monkeypatch):
    original = mail(1, sender=SENDER, message_id="<frage-1@example.org>", attachment=True)
    imap = FakeImap({1: original})
    smtp = FakeSmtp()
    pop = FakePop3([("p1", mail(5, sender=SENDER, message_id="<pop-1@example.org>"), 0)])
    monkeypatch.setattr(imap_channel, "open_imap", imap)
    monkeypatch.setattr(smtp_channel, "open_smtp", smtp)
    monkeypatch.setattr(pop3_channel, "open_pop3", pop)
    return {"imap": imap, "smtp": smtp, "pop": pop}


def setup_mailbox(client, headers, mode: str, protocol: str = "imap") -> int:
    use_case = client.get("/usecases", headers=headers).json()[0]["id"]
    body = {"name": f"Posteo {mode}", "protocol": protocol, "host": "posteo.de", "port": 993 if protocol == "imap" else 995,
            "username": "ich@posteo.de", "password": "imap-passwort", "use_case_id": use_case, "access_mode": mode}
    if mode == "send_with_approval":
        body.update(smtp_host="posteo.de", smtp_port=465, from_email="ich@posteo.de", from_name="Ich bei Posteo")
    response = client.post("/mailboxes", headers=headers, json=body)
    assert response.status_code == 201, response.text
    return response.json()["id"]


def ingest_from_mailbox(mailbox_id: int) -> int:
    with get_session() as session:
        assert poll_mailbox(session, session.get(Mailbox, mailbox_id)) == 1
        job = session.exec(select(Job).where(Job.mailbox_id == mailbox_id)).one()
    run_worker_until_idle()  # Auswertung mit dem Mock-Modell
    return job.id


def reply_body(draft: dict, **extra) -> dict:
    return {"subject": draft["subject"], "body": BODY, "recipient_email": draft["recipient_email"], **extra}


def test_read_only_allows_drafting_but_never_touches_the_mailbox(client, admin_headers, fakes):
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "read_only"))
    assert client.get(f"/jobs/{job_id}", headers=admin_headers).json()["status"] != "queued"
    options = client.get(f"/jobs/{job_id}/reply", headers=admin_headers).json()
    assert options["mailbox"]["access_mode"] == "read_only" and options["recipient_email"] == SENDER
    assert (options["can_draft"], options["can_save_draft"], options["can_send"]) == (True, False, False)
    draft = client.post(f"/jobs/{job_id}/reply/draft", headers=admin_headers).json()
    assert draft["subject"] == "Re: Anfrage 1" and draft["generated_by"] == "mock" and "[" in draft["body"]
    saved = client.post(f"/jobs/{job_id}/reply/save-draft", headers=admin_headers, json=reply_body(draft))
    sent = client.post(f"/jobs/{job_id}/reply/send", headers=admin_headers, json=reply_body(draft, confirm=True))
    assert saved.status_code == sent.status_code == 403
    assert saved.json()["detail"]["code"] == sent.json()["detail"]["code"] == "mode_forbids"
    # Das Postfach hat nur Lesebefehle gesehen; SMTP wurde nie geöffnet
    assert fakes["imap"].mutating_commands() == [] and fakes["imap"].appended == []
    assert not hasattr(fakes["smtp"], "config") and fakes["smtp"].sent == []


def test_drafts_mode_appends_threaded_reply_to_drafts_only(client, admin_headers, fakes):
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "drafts"))
    options = client.get(f"/jobs/{job_id}/reply", headers=admin_headers).json()
    assert (options["can_save_draft"], options["can_send"]) == (True, False)
    draft = client.post(f"/jobs/{job_id}/reply/draft", headers=admin_headers).json()
    response = client.post(f"/jobs/{job_id}/reply/save-draft", headers=admin_headers, json=reply_body(draft))
    assert response.status_code == 200, response.text
    assert response.json()["folder"] == "Drafts"
    folder, flags, raw = fakes["imap"].appended[0]
    assert (folder, flags) == ('"Drafts"', "(\\Draft \\Seen)")
    message = email.message_from_bytes(raw)
    assert message["To"] == SENDER and message["Subject"] == "Re: Anfrage 1"
    assert message["In-Reply-To"] == "<frage-1@example.org>" and message["References"] == "<frage-1@example.org>"
    assert message["Message-ID"].endswith("@posteo.de>") and message["From"] == "ich@posteo.de"
    assert "vertraulichem Inhalt" in message.get_payload(decode=True).decode()
    assert [c[0] for c in fakes["imap"].mutating_commands()] == ["APPEND"]
    assert client.post(f"/jobs/{job_id}/reply/send", headers=admin_headers,
                       json=reply_body(draft, confirm=True)).status_code == 403
    assert fakes["smtp"].sent == []


def test_send_with_approval_needs_confirmation_and_goes_only_to_the_sender(client, admin_headers, fakes):
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "send_with_approval"))
    draft = client.post(f"/jobs/{job_id}/reply/draft", headers=admin_headers).json()
    url = f"/jobs/{job_id}/reply/send"
    unconfirmed = client.post(url, headers=admin_headers, json=reply_body(draft))
    assert unconfirmed.status_code == 422 and unconfirmed.json()["detail"]["code"] == "confirm_required"
    other = client.post(url, headers=admin_headers, json=reply_body(draft, confirm=True, recipient_email="x@evil.example"))
    assert other.status_code == 422 and other.json()["detail"]["code"] == "recipient_mismatch"
    assert fakes["smtp"].sent == []
    response = client.post(url, headers=admin_headers, json=reply_body(draft, confirm=True))
    assert response.status_code == 200, response.text
    assert response.json()["sent_copy_folder"] == "Sent" and response.json()["warning"] is None
    message, from_addr, to_addrs = fakes["smtp"].sent[0]
    assert to_addrs == [SENDER] and from_addr == "ich@posteo.de"
    assert message["From"] == "Ich bei Posteo <ich@posteo.de>" and message["In-Reply-To"] == "<frage-1@example.org>"
    assert fakes["smtp"].config.password == "imap-passwort" and fakes["smtp"].config.tls == "ssl"
    folder, flags, _ = fakes["imap"].appended[0]
    assert (folder, flags) == ('"Sent"', "(\\Seen)")
    with get_session() as session:
        entry = session.exec(select(AuditLog).where(AuditLog.action == "reply.sent")).one()
    assert entry.details == {"mailbox_id": entry.details["mailbox_id"], "sent_copy": True, "ai_generated": False, "body_chars": len(BODY),
                             "body_sha256": hashlib.sha256(BODY.encode()).hexdigest()}
    assert SENDER not in json.dumps(entry.details) and "Anfrage" not in json.dumps(entry.details)


def test_reply_rate_limit(client, admin_headers, fakes, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_replies_per_minute", 2)
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "send_with_approval"))
    body = {"subject": "Re: Anfrage 1", "body": "Text", "confirm": True}
    codes = [client.post(f"/jobs/{job_id}/reply/send", headers=admin_headers, json=body).status_code for _ in range(3)]
    assert codes == [200, 200, 429] and len(fakes["smtp"].sent) == 2


def test_failed_sent_copy_is_reported_but_mail_is_sent(client, admin_headers, fakes):
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "send_with_approval"))
    fakes["imap"].folders = [("\\HasNoChildren", "INBOX")]
    response = client.post(f"/jobs/{job_id}/reply/send", headers=admin_headers,
                           json={"subject": "Re", "body": "Text", "confirm": True}).json()
    assert response["ok"] is True and response["sent_copy_folder"] is None and "Gesendet" in response["warning"]
    assert len(fakes["smtp"].sent) == 1


def test_smtp_failure_is_sanitized(client, admin_headers, fakes, monkeypatch):
    monkeypatch.setattr(smtp_channel, "open_smtp", FakeSmtp(login_error=True))
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "send_with_approval"))
    response = client.post(f"/jobs/{job_id}/reply/send", headers=admin_headers,
                           json={"subject": "Re", "body": "Text", "confirm": True})
    assert response.status_code == 502
    assert response.json()["detail"] == {"code": "mail_failed",
                                         "message": "Verbindung oder Anmeldung am SMTP-Server fehlgeschlagen"}
    assert "imap-passwort" not in response.text and fakes["imap"].appended == []


def test_pop3_mailbox_can_send_without_sent_copy_but_not_store_drafts(client, admin_headers, fakes):
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "send_with_approval", protocol="pop3"))
    options = client.get(f"/jobs/{job_id}/reply", headers=admin_headers).json()
    assert (options["can_save_draft"], options["can_send"]) == (False, True)
    assert client.post(f"/jobs/{job_id}/reply/save-draft", headers=admin_headers,
                       json={"subject": "Re", "body": "x"}).status_code == 403
    response = client.post(f"/jobs/{job_id}/reply/send", headers=admin_headers,
                           json={"subject": "Re: Anfrage 5", "body": "Text", "confirm": True}).json()
    assert response["sent_copy_folder"] is None and response["warning"] is None
    assert fakes["smtp"].sent[0][2] == [SENDER]
    assert not any(c.startswith("DELE") for c in fakes["pop"].commands)


def test_model_sees_mail_text_but_no_attachment(client, admin_headers, fakes, monkeypatch):
    seen = []

    class Spy:
        model_id = "spy"

        async def complete_json(self, request):
            seen.append(request)
            return LLMResult({"body": "Antwort"}, "spy")

    monkeypatch.setattr(replies_service.model_access, "require", lambda tenant, model_id: Spy())
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "read_only"))
    draft = client.post(f"/jobs/{job_id}/reply/draft", headers=admin_headers).json()
    assert draft["body"] == "Antwort" and draft["generated_by"] == "spy"
    prompt = seen[0].prompt + seen[0].system
    assert "Anfrage Nummer 1" in prompt and "PDF" not in prompt and "geheim" not in prompt


def test_reply_endpoints_respect_tenants_and_jobs_without_mailbox(client, seeded, admin_headers, fakes):
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "send_with_approval"))
    other = new_tenant("fremd")
    reviewer = make_user("pruefer@fremd.example")
    add_member(reviewer, other.id, Role.REVIEWER)
    headers_b = bearer(reviewer, "fremd")
    for method, path, body in [("get", "reply", None), ("post", "reply/draft", None),
                               ("post", "reply/save-draft", {"subject": "a", "body": "b"}),
                               ("post", "reply/send", {"subject": "a", "body": "b", "confirm": True})]:
        response = getattr(client, method)(f"/jobs/{job_id}/{path}", headers=headers_b,
                                           **({"json": body} if body else {}))
        assert response.status_code == 404, path
    assert fakes["smtp"].sent == []
    api_job = client.post("/ingest", headers=admin_headers, json={"use_case": "kundenservice", "text": "Hallo"}).json()
    options = client.get(f"/jobs/{api_job['job_id']}/reply", headers=admin_headers).json()
    assert options["mailbox"] is None and options["can_draft"] is False
    assert client.post(f"/jobs/{api_job['job_id']}/reply/draft", headers=admin_headers).status_code == 409


def test_followup_uses_the_mailbox_smtp_when_allowed(client, admin_headers, fakes, monkeypatch):
    global_sent = []
    monkeypatch.setattr(followup, "_send_smtp", global_sent.append)
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "send_with_approval"))
    response = client.post(f"/jobs/{job_id}/followup/send", headers=admin_headers,
                           json={"subject": "Rückfrage", "body": "Bitte Vertragsnummer nennen", "confirm": True})
    assert response.status_code == 200, response.text
    assert global_sent == [] and fakes["smtp"].sent[0][2] == [SENDER]


def test_reply_monitoring_events(client, admin_headers, fakes, tmp_path, monkeypatch):
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "send_with_approval"))
    monkeypatch.setattr(settings, "monitoring_events_dir", str(tmp_path))
    client.post(f"/jobs/{job_id}/reply/save-draft", headers=admin_headers, json={"subject": "Re", "body": "x"})
    client.post(f"/jobs/{job_id}/reply/send", headers=admin_headers, json={"subject": "Re", "body": "x", "confirm": True})
    lines = (tmp_path / "api" / "events.log").read_text().splitlines()
    assert lines == ['{"v":2,"event":"mail_out","action":"draft","outcome":"ok"}',
                     '{"v":2,"event":"mail_out","action":"send","outcome":"ok"}']


def test_thread_headers_follow_rfc5322():
    job = Job(tenant_id=1, use_case_id=1, use_case_version=1, input_text="x", model_id="mock",
              message_id="<b@example.org>", in_reply_to="<a@example.org>")
    assert replies_service.thread_headers(job) == {"In-Reply-To": "<b@example.org>",
                                                   "References": "<a@example.org> <b@example.org>"}
    job.message_id = "<abc@ohne-message-id.invalid>"
    assert replies_service.thread_headers(job) == {}
    job.message_id = "<x@y>\r\nBcc: a@b.c"
    assert replies_service.thread_headers(job) == {}
    assert replies_service.reply_subject("AW: Frage") == "AW: Frage"
    assert replies_service.reply_subject("Frage\r\nBcc: x") == "Re: Frage Bcc: x"


def test_disabled_write_modes_neither_store_nor_send(client, admin_headers, fakes, monkeypatch):
    job_id = ingest_from_mailbox(setup_mailbox(client, admin_headers, "send_with_approval"))
    monkeypatch.setattr(settings, "mail_access_modes", ["read_only"])
    options = client.get(f"/jobs/{job_id}/reply", headers=admin_headers).json()
    assert (options["can_draft"], options["can_save_draft"], options["can_send"]) == (True, False, False)
    assert "nicht freigeschaltet" in options["reason"]
    body = {"subject": "Re: Anfrage 1", "body": "Text", "confirm": True}
    assert client.post(f"/jobs/{job_id}/reply/save-draft", headers=admin_headers, json=body).status_code == 403
    assert client.post(f"/jobs/{job_id}/reply/send", headers=admin_headers, json=body).status_code == 403
    # Nachfragen weichen nicht auf den globalen SMTP-Zugang aus: Zugriffsmodus und Freischaltung gelten auch hier
    global_sent = []
    monkeypatch.setattr(followup, "_send_smtp", global_sent.append)
    for name, value in {"smtp_host": "smtp.example.org", "smtp_user": "u", "smtp_password": "p",
                        "smtp_from_email": "lab@example.org"}.items():
        monkeypatch.setattr(settings, name, value)
    blocked = client.post(f"/jobs/{job_id}/followup/send", headers=admin_headers,
                          json={"subject": "Rückfrage", "body": "Text", "confirm": True})
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "send_not_allowed"
    assert global_sent == []
    assert fakes["imap"].mutating_commands() == [] and fakes["smtp"].sent == []
