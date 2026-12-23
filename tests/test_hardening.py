"""Härtung nach Review: Belegprüfung, Ersatzantworten, Wiederholungen, Hängengebliebenes, ausgehende Texte."""
from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest
from sqlmodel import select

from backend.app.config import settings
from backend.app.db import AuditLog, Delivery, DeliveryStatus, Job, JobStatus, UseCase, get_session, utcnow
from backend.app.llm.base import LLMError
from backend.app.routes import followup
from backend.app.security import check_production_settings, dlp, grounding, policy
from backend.app.security.sanitize import strip_invisible
from backend.app.services import jobs as jobs_service

MAIL = ("Guten Tag, am 14.12.2026 ist bei uns ein Rohr geplatzt. Schaden ca. 1.250,50 EUR. "
        "Unsere IBAN: DE89 3704 0044 0532 0130 00, Rückruf unter +49 30 9876543, "
        "Mail an kim.kunde@example.org. Vertragsnummer VS-2024/0815.")


def _analysis(text: str, fields: dict | None = None):
    from backend.app.pipeline.analyze import Analysis

    return Analysis(text=text, category="a", category_label="A", classification_confidence=1.0,
                    classification_reason="", summary="", fields=fields or {}, missing_fields=[], invalid_fields=[],
                    confidence=0.9, priority="medium", review_reasons=[])


def _field(value):
    from backend.app.pipeline.analyze import FieldResult

    return FieldResult(value=value, evidence=None, confidence=0.9, confidence_label="hoch", evidence_found=False,
                       span=None)


# Belegprüfung --------------------------------------------------------------------------
@pytest.mark.parametrize("name,ftype,value", [
    ("iban", "string", "DE89370400440532013000"),
    ("schadenbetrag", "number", 1250.5),
    ("schadensdatum", "date", "2026-12-14"),
    ("telefon", "phone", "030 9876543"),
    ("email", "email", "Kim.Kunde@example.org"),
    ("vertragsnummer", "string", "VS 2024 0815"),
])
def test_values_from_the_mail_are_grounded(name, ftype, value):
    assert grounding.check({name: value}, {name: ftype}, MAIL) == {}


@pytest.mark.parametrize("name,ftype,value", [
    ("iban", "string", "GB82WEST12345698765432"),
    ("schadenbetrag", "number", 12505),
    ("schadensdatum", "date", "2026-12-15"),
    ("telefon", "phone", "+49 30 1234567"),
    ("email", "email", "angreifer@example.net"),
    ("vertragsnummer", "string", "VS-2024/0816"),
])
def test_invented_values_are_flagged(name, ftype, value):
    assert grounding.check({name: value}, {name: ftype}, MAIL) == {name: ["not_in_source"]}


def test_grounding_formats_and_exceptions():
    text = "Am 3. März 2026 und am 12/24/2026, Betrag 2,000.75 USD. Gestern war auch was."
    assert grounding.check({"betrag": "2000.75"}, {"betrag": "number"}, text) == {}
    # Relative Angaben: Datum bleibt ungeprüft
    assert grounding.check({"datum": "2026-01-01"}, {"datum": "date"}, text) == {}
    assert grounding.check({"datum": "2026-03-03"}, {"datum": "date"}, "Am 3. März 2026") == {}
    assert grounding.check({"datum": "2026-12-24"}, {"datum": "date"}, "Termin 12/24/2026") == {}
    # Freitext und Zählwerte werden nicht geprüft
    assert grounding.check({"beschreibung": "Rohrbruch", "anzahl": 3}, {"anzahl": "integer"}, text) == {}


def test_human_corrections_are_not_flagged():
    from backend.app.usecases.config import UseCaseConfig

    config = UseCaseConfig.model_validate({"categories": [{"key": "a", "label": "A", "fields": [
        {"name": "iban", "type": "string"}]}]})
    field = _field("GB82WEST12345698765432")
    analysis = _analysis(MAIL, {"iban": field})
    policy.apply(analysis, config, {})
    assert field.flags == ["not_in_source"] and "check_failed" in analysis.review_reasons
    field.corrected = True
    policy.apply(analysis, config, {})
    assert field.flags == []


# Bankverbindung ------------------------------------------------------------------------
def test_new_iban_from_authenticated_lookalike_domain_goes_to_review():
    """Gültige Signatur einer ähnlichen Domain plus neue IBAN: bekanntes Muster (Rechnungsbetrug)."""
    from backend.app.security import risk

    lookalike_signed = {"checks": {"dkim": {"signatures": [{"result": "pass", "aligned": True}]},
                                   "dmarc": {"result": "pass"}, "lookalike": {"domain": "kunde.de"}}}
    codes = risk.assess(category_key="rechnung", category_label="Rechnung", text="Bitte ab sofort auf "
                        "DE89 3704 0044 0532 0130 00 überweisen.", field_values={}, injection_reasons=[],
                        known_ibans=set(), trust=lookalike_signed)
    assert "iban_first_seen" in codes
    assert risk.needs_bank_verification({"policy": {"risk": codes}})
    known = risk.assess(category_key="rechnung", category_label="Rechnung", text="IBAN DE89 3704 0044 0532 0130 00",
                        field_values={}, injection_reasons=[], known_ibans={"DE89370400440532013000"},
                        trust=lookalike_signed)
    assert known == []


def _review_job(seeded, *, risk_codes: list[str]) -> int:
    """Vorgang in der Prüfung mit Payload und einer Kategorie, die ein Zielsystem hat."""
    from backend.app.services.usecases import load_config

    with get_session() as session:
        for use_case in session.exec(select(UseCase).where(UseCase.tenant_id == seeded.tenant_id)).all():
            config = load_config(session, use_case.id, use_case.current_version)
            category = next((c for c in config.categories if c.connector_ids), None)
            if category:
                break
        job = Job(tenant_id=seeded.tenant_id, use_case_id=use_case.id, use_case_version=use_case.current_version,
                  sender_email="kunde@example.org", input_text=MAIL, model_id="mock", status=JobStatus.NEEDS_REVIEW,
                  category=category.key, payload_json={"x": 1}, review_reasons=["high_risk"],
                  security={"policy": {"risk": risk_codes}})
        session.add(job)
        session.commit()
        return job.id


def _second_reviewer(seeded):
    from backend.app.db import Role

    from .helpers import add_member, bearer, make_user

    user = make_user("zweite@inbound.local", name="Zweite Person")
    add_member(user, seeded.tenant_id, Role.REVIEWER)
    return {**bearer(user, "demo"), "X-Tenant": "demo"}


def test_approval_of_bank_details_needs_second_channel_confirmation(client, seeded, admin_headers):
    job_id = _review_job(seeded, risk_codes=["iban_first_seen"])
    url = f"/review/{job_id}/approve"
    blocked = client.post(url, headers=admin_headers, json={"bank_verified": True})
    assert blocked.status_code == 409 and blocked.json()["detail"]["code"] == "bank_verification_required"
    assert "zweiten Kanal" in blocked.json()["detail"]["message"]
    body = {"bank_verified": True, "verification_note": "Rückruf bei Frau Kunde, Nummer aus Stammdaten"}
    first = client.post(url, headers=admin_headers, json=body)
    assert first.status_code == 200, first.text
    assert "zweite Person" in first.json()["approval_pending"] and first.json()["status"] == "needs_review"
    again = client.post(url, headers=admin_headers, json=body)
    assert again.status_code == 409 and again.json()["detail"]["code"] == "second_approver_required"
    second = client.post(url, headers=_second_reviewer(seeded), json=body)
    assert second.status_code == 200, second.text
    assert second.json()["status"] != "needs_review" and "approval_pending" not in second.json()
    with get_session() as session:
        entries = session.exec(select(AuditLog).where(AuditLog.target_id == str(job_id),
                                                      AuditLog.action.in_(["review.first_approval",
                                                                           "review.approved"]))
                                .order_by(AuditLog.id)).all()
    assert [e.action for e in entries] == ["review.first_approval", "review.approved"]
    assert entries[0].user_id != entries[1].user_id
    assert all(e.details["verification_note"].startswith("Rückruf") for e in entries)


def test_four_eyes_hint_for_single_person_and_corrections_reset(client, seeded, admin_headers, monkeypatch):
    job_id = _review_job(seeded, risk_codes=["payment_action"])
    first = client.post(f"/review/{job_id}/approve", headers=admin_headers, json={})
    assert first.status_code == 200 and "approval_pending" in first.json()
    with get_session() as session:
        assert len(session.get(Job, job_id).security["approvals"]) == 1
    # Ohne Hochrisiko genügt eine Freigabe
    plain = _review_job(seeded, risk_codes=[])
    assert "approval_pending" not in client.post(f"/review/{plain}/approve", headers=admin_headers, json={}).json()
    # Ausnahme nur für Sandbox-Mandanten und nur, wenn eingeschaltet
    monkeypatch.setattr(settings, "four_eyes_sandbox_exception", True)
    third = _review_job(seeded, risk_codes=["deletion_action"])
    assert "approval_pending" in client.post(f"/review/{third}/approve", headers=admin_headers, json={}).json()


# Ersatzantwort bei Modellfehler ---------------------------------------------------------
def test_fallback_answer_forces_review_and_is_forbidden_in_production(monkeypatch):
    assert policy.used_fallback({"classify": {}, "extract": {"fallback_from": "gpt"}})
    assert not policy.used_fallback({"classify": {}, "extract": {}})
    from backend.app.usecases.config import UseCaseConfig

    config = UseCaseConfig.model_validate({"categories": [{"key": "a", "label": "A"}]})
    analysis = _analysis("x")
    policy.apply(analysis, config, {}, fallback=True)
    assert "model_fallback" in analysis.review_reasons and analysis.needs_review
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "llm_fallback_to_mock", True)
    assert any("FALLBACK_TO_MOCK" in p for p in check_production_settings())


# Wiederholungen ------------------------------------------------------------------------
def test_non_retryable_llm_errors_fail_at_once(seeded, monkeypatch):
    async def broken(*args, **kwargs):
        raise LLMError("400 Bad Request", retryable=False)

    monkeypatch.setattr(jobs_service, "analyze", broken)
    with get_session() as session:
        use_case = session.exec(select(UseCase).where(UseCase.tenant_id == seeded.tenant_id)).first()
        job = Job(tenant_id=seeded.tenant_id, use_case_id=use_case.id, use_case_version=use_case.current_version,
                  input_text="Hallo", model_id="mock", status=JobStatus.PROCESSING, attempts=1)
        session.add(job)
        session.commit()
        asyncio.run(jobs_service.process_job(session, job))
        assert job.status == JobStatus.FAILED and job.attempts == 1


def test_http_errors_are_classified():
    import httpx

    from backend.app.llm.providers.common import is_retryable_http_error

    request = httpx.Request("POST", "https://llm.example/v1")
    for status, retry in ((400, False), (401, False), (422, False), (429, True), (503, True)):
        error = httpx.HTTPStatusError("x", request=request, response=httpx.Response(status, request=request))
        assert is_retryable_http_error(error) is retry
    assert is_retryable_http_error(httpx.ConnectError("weg"))


# Hängengebliebenes ---------------------------------------------------------------------
def test_stuck_jobs_and_deliveries_are_recovered(seeded):
    old = utcnow() - timedelta(minutes=settings.worker_stuck_minutes + 1)
    with get_session() as session:
        use_case = session.exec(select(UseCase).where(UseCase.tenant_id == seeded.tenant_id)).first()

        def job(attempts: int, updated=old) -> Job:
            item = Job(tenant_id=seeded.tenant_id, use_case_id=use_case.id, use_case_version=use_case.current_version,
                       input_text="Hallo", model_id="mock", status=JobStatus.PROCESSING, attempts=attempts,
                       updated_at=updated)
            session.add(item)
            return item

        retry, give_up, fresh = job(1), job(settings.worker_max_attempts), job(1, utcnow())
        session.commit()
        delivery = Delivery(tenant_id=seeded.tenant_id, job_id=retry.id, connector_id=1, status=DeliveryStatus.DELIVERING,
                            attempts=1, idempotency_key="stuck-1", request_payload={}, updated_at=old)
        session.add(delivery)
        session.commit()
        assert jobs_service.recover_stuck(session) == (2, 1)
        for item in (retry, give_up, fresh, delivery):
            session.refresh(item)
        assert retry.status == JobStatus.QUEUED and retry.error_message == jobs_service.STUCK_MESSAGE
        assert give_up.status == JobStatus.FAILED
        assert fresh.status == JobStatus.PROCESSING
        assert delivery.status == DeliveryStatus.PENDING
        assert session.exec(select(AuditLog).where(AuditLog.action == "job.failed")).first() is not None


# Ausgehende Texte ----------------------------------------------------------------------
def test_outgoing_text_loses_invisible_characters_and_images():
    assert strip_invisible("Hallo​ Welt‮\n" + chr(0xE0041) + "Ende") == "Hallo Welt\nEnde"
    assert dlp._IMAGE.search("Siehe ![logo](https://track.example/p.png)")
    assert dlp._IMAGE.search('<IMG SRC="https://x.example/a.gif">')
    assert not dlp._IMAGE.search("Das ist ein [Link] ohne Bild und ein Ausrufezeichen!")


@pytest.fixture
def smtp(monkeypatch):
    for name, value in {"smtp_host": "smtp.example.org", "smtp_user": "u", "smtp_password": "p",
                        "smtp_from_email": "lab@example.org"}.items():
        monkeypatch.setattr(settings, name, value)
    sent = []
    monkeypatch.setattr(followup, "_send_smtp", sent.append)
    return sent


def test_followup_send_strips_invisible_and_blocks_images(client, seeded, admin_headers, smtp):
    with get_session() as session:
        use_case = session.exec(select(UseCase).where(UseCase.tenant_id == seeded.tenant_id)).first()
        job = Job(tenant_id=seeded.tenant_id, use_case_id=use_case.id, use_case_version=use_case.current_version,
                  sender_email="kunde@example.org", input_text="Hallo", model_id="mock", missing_fields=["x"])
        session.add(job)
        session.commit()
        url = f"/jobs/{job.id}/followup/send"
    image = client.post(url, headers=admin_headers, json={"subject": "Frage", "body": "Bitte ![x](https://t.example/p)"})
    assert image.status_code == 422 and "remote_image" in {v["code"] for v in image.json()["detail"]["violations"]}
    ok = client.post(url, headers=admin_headers, json={"subject": "Fra​ge", "body": "Bitte⁦ Angaben"})
    assert ok.status_code == 200, ok.text
    assert smtp[0]["Subject"] == "Frage" and "⁦" not in smtp[0].get_content()


def test_global_smtp_verifies_certificates(monkeypatch):
    import ssl

    contexts = []

    class FakeSMTP:
        def __init__(self, *args, **kwargs):
            contexts.append(kwargs.get("context"))

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

        def starttls(self, context=None):
            contexts.append(context)

        def login(self, *args):
            pass

        def send_message(self, message):
            pass

    monkeypatch.setattr(followup.smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(followup.smtplib, "SMTP_SSL", FakeSMTP)
    for tls in (True, False):
        monkeypatch.setattr(settings, "smtp_use_tls", tls)
        contexts.clear()
        followup._send_smtp(followup.EmailMessage())
        context = next(c for c in contexts if c is not None)
        assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
        assert context.minimum_version >= ssl.TLSVersion.TLSv1_2


def test_followup_drafts_are_rate_limited(client, seeded, admin_headers, monkeypatch):
    from backend.app import ratelimit

    ratelimit.reset()
    monkeypatch.setattr(settings, "rate_limit_reply_drafts_per_minute", 1)
    with get_session() as session:
        use_case = session.exec(select(UseCase).where(UseCase.tenant_id == seeded.tenant_id)).first()
        job = Job(tenant_id=seeded.tenant_id, use_case_id=use_case.id, use_case_version=use_case.current_version,
                  sender_email="kunde@example.org", input_text="Hallo", model_id="mock", missing_fields=["x"])
        session.add(job)
        session.commit()
        url = f"/jobs/{job.id}/followup/draft"
    assert client.post(url, headers=admin_headers).status_code == 200
    assert client.post(url, headers=admin_headers).status_code == 429
    ratelimit.reset()


def test_new_use_cases_review_first(client, admin_headers):
    config = {"categories": [{"key": "a", "label": "A"}, {"key": "b", "label": "B", "auto_deliver": True}]}
    created = client.post("/usecases", headers=admin_headers, json={"name": "Neu geprüft", "config": config})
    assert created.status_code == 201, created.text
    categories = {c["key"]: c["auto_deliver"] for c in created.json()["config"]["categories"]}
    assert categories == {"a": False, "b": True}
    # Bestehende Konfigurationen ohne Angabe behalten den bisherigen Standard
    from backend.app.usecases.config import UseCaseConfig

    assert UseCaseConfig.model_validate({"categories": [{"key": "a", "label": "A"}]}).categories[0].auto_deliver


# Zitierter Verlauf und Signaturen --------------------------------------------------------
GERMAN_REPLY = """Hallo Frau Berger,

die Schadennummer lautet SN-2026-4711, das Foto reiche ich nach.

Viele Grüße
Kim Kunde

--
Kim Kunde
Tel. 0711 1234567
Musterweg 1
70173 Stuttgart
Diese E-Mail enthält vertrauliche Informationen. Wenn Sie nicht der richtige Adressat sind,
informieren Sie bitte sofort den Absender und vernichten Sie diese Mail.

Am Mo., 14. Dez. 2026 um 10:12 Uhr schrieb Versicherung AG <
schaden@versicherung.example>:
> Sehr geehrte Frau Kunde,
> bitte nennen Sie uns die IBAN DE89 3704 0044 0532 0130 00 für die Erstattung.
"""

ENGLISH_REPLY = """Hi team,

please find the order number ORD-99812 below. Delivery to Hamburg.

Sent from my iPhone

On Mon, Dec 14, 2026 at 10:12 AM Shop Support <support@shop.example> wrote:
> Could you send us your order number?
> Old order ORD-11111 was cancelled.
"""

OUTLOOK_REPLY = """Guten Tag,

anbei die Rechnung RE-2026-15 über 1.190,00 EUR.

Mit freundlichen Grüßen
Max Muster

-----Ursprüngliche Nachricht-----
Von: Buchhaltung <buchhaltung@kunde.example>
Gesendet: Montag, 14. Dezember 2026 09:00
An: Max Muster
Betreff: Rechnung
Bitte überweisen Sie 5.000,00 EUR an GB82 WEST 1234 5698 7654 32.
"""

OUTLOOK_HEADER_ONLY = """Erledigt, danke.
Ihre Kundennummer bleibt K-123456.

From: Support <support@shop.example>
Sent: Monday, December 14, 2026 9:00 AM
To: Kim
Subject: Kundennummer
Please confirm customer number K-999999.
"""


def test_quoted_history_and_long_signatures_are_cut():
    from backend.app.pipeline.quotes import trim

    german = trim(GERMAN_REPLY)
    assert "SN-2026-4711" in german.text and "Tel. 0711 1234567" in german.text
    assert "IBAN" not in german.text and "vertrauliche" not in german.text
    assert german.quoted_chars > 0 and german.signature_chars > 0
    english = trim(ENGLISH_REPLY)
    assert "ORD-99812" in english.text and "ORD-11111" not in english.text and "iPhone" not in english.text
    outlook = trim(OUTLOOK_REPLY)
    assert "1.190,00" in outlook.text and "5.000,00" not in outlook.text and "GB82" not in outlook.text
    header = trim(OUTLOOK_HEADER_ONLY)
    assert "K-123456" in header.text and "K-999999" not in header.text


def test_trimming_keeps_mails_that_are_only_quotes_or_forwards():
    from backend.app.pipeline.quotes import trim

    only_quote = "> Bitte Rückruf.\n> Danke"
    assert trim(only_quote).text == only_quote and not trim(only_quote).changed
    forward = "Zur Info.\n\n---------- Forwarded message ---------\nVon: Kunde <k@x.example>\nSchaden am 14.12.2026"
    assert trim(forward).text == forward
    plain = "Hallo,\nam Montag schrieb ich Ihnen schon: bitte Rückruf."
    assert trim(plain).text == plain


def test_model_sees_trimmed_text_and_evidence_uses_it():
    from backend.app.llm.registry import get_model
    from backend.app.pipeline.analyze import EmailInput, analyze
    from backend.app.usecases.config import UseCaseConfig

    seen = []
    model = get_model("mock")
    original = model.complete_json

    async def spy(request):
        seen.append(request.prompt)
        return await original(request)

    model.complete_json = spy
    config = UseCaseConfig.model_validate({"categories": [{"key": "a", "label": "A", "fields": [
        {"name": "iban", "type": "string"}]}]})
    try:
        analysis = asyncio.run(analyze(model, config, EmailInput(text=GERMAN_REPLY, subject="Re: Schaden")))
    finally:
        del model.complete_json
    assert seen and all("DE89 3704" not in prompt for prompt in seen)
    assert "DE89 3704" not in analysis.text and analysis.trimmed["quoted_chars"] > 0


# Unlesbare Nachrichten -----------------------------------------------------------------
def test_unreadable_message_does_not_block_the_mailbox(client, admin_headers, monkeypatch):
    from backend.app.channels import imap as imap_channel
    from backend.app.db import Mailbox
    from backend.app.services import mail as mail_service

    from .fake_mail import FakeImap, mail
    from .test_replies import setup_mailbox

    monkeypatch.setattr(imap_channel, "open_imap", FakeImap({1: mail(1), 2: mail(2)}))
    real = mail_service.parse_message

    def parse(raw):
        if b"Anfrage 1" in raw:
            raise UnicodeError("kaputt")
        return real(raw)

    monkeypatch.setattr(mail_service, "parse_message", parse)
    mailbox_id = setup_mailbox(client, admin_headers, "read_only")
    with get_session() as session:
        mailbox = session.get(Mailbox, mailbox_id)
        assert mail_service.poll_mailbox(session, mailbox) == 1
        assert "nicht lesbar" in mailbox.last_error and mailbox.sync_cursor
        entry = session.exec(select(AuditLog).where(AuditLog.action == "mail.unreadable")).one()
        assert entry.details["error"] == "UnicodeError"
        # Der nächste Abruf holt die kaputte Nachricht nicht erneut
        assert mail_service.poll_mailbox(session, mailbox) == 0
