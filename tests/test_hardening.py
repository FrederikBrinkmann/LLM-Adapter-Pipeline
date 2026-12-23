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


def test_record_dir_is_forbidden_in_production(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "llm_record_dir", str(tmp_path))
    assert any("LLM_RECORD_DIR" in p for p in check_production_settings())


def test_provider_error_bodies_are_not_stored():
    import httpx

    from backend.app.llm.providers.common import format_http_error

    request = httpx.Request("POST", "https://llm.example/v1/chat/completions")
    secret = "Kim Kunde, IBAN DE89 3704 0044 0532 0130 00"
    response = httpx.Response(400, request=request, json={"error": {
        "type": "invalid_request_error", "message": f"Fehler in: {secret}"}})
    text = format_http_error("Anbieter", httpx.HTTPStatusError("x", request=request, response=response))
    assert text == "Anbieter: HTTP 400 (invalid_request_error)" and "Kim" not in text
    plain = httpx.Response(500, request=request, text=f"<html>{secret}</html>")
    assert format_http_error("Anbieter", httpx.HTTPStatusError("x", request=request, response=plain)) == \
        "Anbieter: HTTP 500"
    transport = httpx.ConnectError(f"verbindung zu {secret}")
    assert format_http_error("Anbieter", transport) == "Anbieter: ConnectError"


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
    image = client.post(url, headers=admin_headers, json={"confirm": True, "subject": "Frage", "body": "Bitte ![x](https://t.example/p)"})
    assert image.status_code == 422 and "remote_image" in {v["code"] for v in image.json()["detail"]["violations"]}
    ok = client.post(url, headers=admin_headers, json={"confirm": True, "subject": "Fra​ge", "body": "Bitte⁦ Angaben"})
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


# Ort der Verarbeitung: externe Modelle nur mit Freigabe je Modell ----------------------------
def _register(model_id: str, location: str, **extra):
    import dataclasses

    from backend.app.llm.adapter import LLMAdapter
    from backend.app.llm.registry import get_model, register_model

    base = get_model("mock")
    register_model(LLMAdapter(dataclasses.replace(base.config, model_id=model_id, data_location=location, **extra)))


@pytest.fixture()
def external_models():
    """Kopien des Mock-Modells, die angeblich in den USA, der EU bzw. China verarbeiten."""
    from backend.app.llm.registry import REGISTERED_MODELS

    _register("mock-us", "us", base_url="https://api.anthropic.com/v1")
    _register("mock-eu", "eu")
    _register("mock-cn", "cn")
    yield
    for model_id in ("mock-us", "mock-eu", "mock-cn"):
        REGISTERED_MODELS.pop(model_id, None)


def _tenant_admin(slug: str):
    from backend.app.db import Role
    from tests.helpers import add_member, bearer, make_user, new_tenant

    tenant = new_tenant(slug)
    user = make_user(f"admin@{slug}.example")
    add_member(user, tenant.id, Role.ADMIN)
    return tenant, bearer(user, slug), user


SIMPLE = {"categories": [{"key": "a", "label": "A", "fields": [{"name": "kunde", "type": "string"}]}]}


def _ingest(client, headers, uc, model_id):
    return client.post("/ingest", headers=headers, json={"use_case": uc, "text": "Hallo", "model_id": model_id})


def test_external_models_need_a_documented_opt_in_per_model(client, external_models):
    tenant, headers, user = _tenant_admin("ort-eu")
    created = client.post("/usecases", headers=headers, json={"name": "Ort", "config": SIMPLE})
    assert created.status_code == 201, created.text
    uc = created.json()["id"]
    models = {m["model_id"]: m for m in client.get("/models", headers=headers).json()}
    assert models["mock"]["allowed"] is True and models["mock"]["opt_in_text"] is None
    assert models["mock-us"]["allowed"] is False and models["mock-us"]["location_note"] == "USA, Standardvertragsklauseln"
    assert models["mock-eu"]["allowed"] is False  # auch EU-Anbieter sind extern
    assert models["mock-cn"]["test_data_only"] and "Nur für Test- und Beispieldaten" in models["mock-cn"]["opt_in_text"]

    ingest = _ingest(client, headers, uc, "mock-us")
    assert ingest.status_code == 403 and ingest.json()["detail"]["code"] == "model_not_allowed"
    assert client.post(f"/usecases/{uc}/dry-run", headers=headers,
                       json={"text": "Hallo", "model_id": "mock-eu"}).status_code == 403
    assert client.put(f"/usecases/{uc}/config", headers=headers,
                      json={"config": {**SIMPLE, "default_model": "mock-us"}, "note": "US"}).status_code == 403
    with get_session() as session:
        assert not session.exec(select(Job).where(Job.tenant_id == tenant.id)).all()

    # Freigabe nur mit Bestätigung des Hinweistexts; protokolliert mit wer, wann, welches Modell, welcher Text
    refused = client.post("/tenant/model-opt-ins/mock-us", headers=headers, json={"acknowledged": False})
    assert refused.status_code == 422 and "Standardvertragsklauseln" in refused.json()["detail"]["message"]
    done = client.post("/tenant/model-opt-ins/mock-us", headers=headers, json={"acknowledged": True})
    assert done.status_code == 200
    entry = done.json()["settings"]["model_opt_ins"]["mock-us"]
    assert entry["by_user_id"] == user.id and entry["at"] and entry["text"] == models["mock-us"]["opt_in_text"]
    with get_session() as session:
        log = session.exec(select(AuditLog).where(AuditLog.tenant_id == tenant.id,
                                                  AuditLog.action == "tenant.model_opt_in")).one()
        assert log.user_id == user.id and log.details["model_id"] == "mock-us" and log.details["text"]
    assert _ingest(client, headers, uc, "mock-us").status_code == 202
    assert _ingest(client, headers, uc, "mock-eu").status_code == 403  # Freigabe gilt je Modell
    assert client.put(f"/usecases/{uc}/config", headers=headers,
                      json={"config": {**SIMPLE, "default_model": "mock-us"}, "note": "US"}).status_code == 200


def test_china_model_only_for_test_data_never_as_default(client, external_models):
    tenant, headers, _ = _tenant_admin("ort-cn")
    uc = client.post("/usecases", headers=headers, json={"name": "Ort", "config": SIMPLE}).json()["id"]
    assert client.post("/tenant/model-opt-ins/mock-cn", headers=headers, json={"acknowledged": True}).status_code == 200
    assert _ingest(client, headers, uc, "mock-cn").status_code == 202  # ausdrücklich, für Testdaten
    saved = client.put(f"/usecases/{uc}/config", headers=headers,
                       json={"config": {**SIMPLE, "default_model": "mock-cn"}, "note": "CN"})
    assert saved.status_code == 403 and "nie Standardmodell" in saved.json()["detail"]["message"]


def test_professional_secrecy_allows_only_local_models(client, external_models):
    tenant, headers, _ = _tenant_admin("ort-203")
    uc = client.post("/usecases", headers=headers, json={"name": "Ort", "config": SIMPLE}).json()["id"]
    client.post("/tenant/model-opt-ins/mock-eu", headers=headers, json={"acknowledged": True})
    assert _ingest(client, headers, uc, "mock-eu").status_code == 202
    assert client.patch("/tenant/settings", headers=headers, json={"professional_secrecy": True}).status_code == 200
    blocked = _ingest(client, headers, uc, "mock-eu")
    assert blocked.status_code == 403 and "Berufsgeheimnisträger" in blocked.json()["detail"]["message"]
    again = client.post("/tenant/model-opt-ins/mock-us", headers=headers, json={"acknowledged": True})
    assert again.status_code == 409 and again.json()["detail"]["code"] == "professional_secrecy"
    assert _ingest(client, headers, uc, "mock").status_code == 202


def test_existing_tenants_get_no_silent_opt_in(tmp_path, monkeypatch, external_models):
    """Die Migration gibt bestehenden Mandanten keine externen Modelle frei."""
    import sqlalchemy as sa
    from alembic import command
    from alembic.config import Config

    from backend.app.db import Tenant
    from backend.app.llm.registry import get_model
    from backend.app.services import model_access

    url = f"sqlite:///{tmp_path / 'm.db'}"
    monkeypatch.setattr(type(settings), "database_url", property(lambda self: url))
    cfg = Config("backend/alembic.ini")
    cfg.set_main_option("script_location", "backend/alembic")
    command.upgrade(cfg, "4f2a9c1e7b3d")
    engine = sa.create_engine(url)
    with engine.begin() as conn:
        conn.execute(sa.text("INSERT INTO tenants (name, slug, active, settings, is_sandbox, created_at) "
                             "VALUES ('Alt', 'alt', 1, '{\"third_country_models\": true}', 0, '2026-01-01')"))
    command.upgrade(cfg, "head")
    with engine.connect() as conn:
        stored = conn.execute(sa.text("SELECT settings FROM tenants WHERE slug = 'alt'")).scalar_one()
    engine.dispose()
    tenant = Tenant(name="Alt", slug="alt", settings=__import__("json").loads(stored))
    assert not any(model_access.allowed(tenant, get_model(m)) for m in ("mock-us", "mock-eu", "mock-cn"))
    assert model_access.allowed(tenant, get_model("mock"))


def test_worker_stops_when_opt_in_was_withdrawn(client, external_models):
    from tests.test_api import run_worker_until_idle

    tenant, headers, _ = _tenant_admin("ort-zurueck")
    client.post("/tenant/model-opt-ins/mock-us", headers=headers, json={"acknowledged": True})
    uc = client.post("/usecases", headers=headers, json={"name": "Ort", "config": SIMPLE}).json()["id"]
    job_id = _ingest(client, headers, uc, "mock-us").json()["job_id"]
    assert client.delete("/tenant/model-opt-ins/mock-us", headers=headers).status_code == 200
    run_worker_until_idle()
    with get_session() as session:
        job = session.get(Job, job_id)
        assert job.status == JobStatus.FAILED and job.attempts == 1 and "nicht freigegeben" in job.error_message


# Idempotenz beim Einliefern -------------------------------------------------------------
def test_ingest_is_idempotent_per_key_and_tenant(client, admin_headers):
    body = {"use_case": "kundenservice", "text": "Bitte Rückruf.", "sender_email": "a@example.org"}
    first = client.post("/ingest", headers={**admin_headers, "Idempotency-Key": "auftrag-42"}, json=body)
    again = client.post("/ingest", headers={**admin_headers, "Idempotency-Key": "auftrag-42"}, json=body)
    assert first.status_code == 202 and again.status_code == 200
    assert again.json()["job_id"] == first.json()["job_id"] and again.json()["duplicate"] is True
    other = client.post("/ingest", headers={**admin_headers, "Idempotency-Key": "auftrag-43"}, json=body)
    assert other.status_code == 202 and other.json()["job_id"] != first.json()["job_id"]

    # Ohne Header zählt die Message-ID (spitze Klammern und Groß-/Kleinschreibung egal)
    mid = {**body, "message_id": "<Abc-1@mail.example>"}
    one = client.post("/ingest", headers=admin_headers, json=mid)
    two = client.post("/ingest", headers=admin_headers, json={**mid, "message_id": "abc-1@mail.example"})
    assert one.status_code == 202 and two.status_code == 200 and two.json()["job_id"] == one.json()["job_id"]

    # Derselbe Schlüssel in einem anderen Mandanten ist ein eigener Vorgang
    tenant, headers, _ = _tenant_admin("idem-zwei")
    uc = client.post("/usecases", headers=headers, json={"name": "Idem", "config": SIMPLE}).json()["id"]
    own = client.post("/ingest", headers={**headers, "Idempotency-Key": "auftrag-42"},
                      json={"use_case": uc, "text": "Hallo"})
    assert own.status_code == 202 and own.json()["job_id"] != first.json()["job_id"]


def test_same_idempotency_key_with_other_content_is_a_conflict(client, admin_headers):
    body = {"use_case": "kundenservice", "text": "Bitte Rückruf.", "sender_email": "a@example.org"}
    headers = {**admin_headers, "Idempotency-Key": "auftrag-77"}
    first = client.post("/ingest", headers=headers, json=body)
    assert first.status_code == 202
    # Gleicher Inhalt in anderer Schlüsselreihenfolge: kanonisch gleich, also der alte Vorgang
    reordered = {"sender_email": "a@example.org", "text": "Bitte Rückruf.", "use_case": "kundenservice"}
    same = client.post("/ingest", headers=headers, json=reordered)
    assert same.status_code == 200 and same.json()["job_id"] == first.json()["job_id"]
    changed = client.post("/ingest", headers=headers, json={**body, "text": "Bitte Rückruf, dringend."})
    assert changed.status_code == 409
    assert changed.json()["detail"]["code"] == "idempotency_conflict"
    assert changed.json()["detail"]["job_id"] == first.json()["job_id"]
    with get_session() as session:
        assert len(session.exec(select(Job).where(Job.ingest_key.is_not(None))).all()) >= 1
        stored = session.get(Job, first.json()["job_id"])
        assert stored.ingest_body_sha256 and len(stored.ingest_body_sha256) == 64


# Mapping: Länge und JSON ----------------------------------------------------------------
def test_mapping_caps_model_strings_and_keeps_json_values(monkeypatch):
    from backend.app.pipeline.analyze import EmailInput, apply_mapping, mapping_context
    from backend.app.usecases.config import UseCaseConfig
    from backend.app.usecases.mapping import render_mapping_local

    monkeypatch.setattr(settings, "mapping_max_model_chars", 100)
    config = UseCaseConfig.model_validate({**SIMPLE, "default_mapping": {"title": "Fall: {{ summary }}",
                                                                         "kunde": "{{ fields.kunde }}"}})
    analysis = _analysis("x", {"kunde": _field('Kim", "admin": true, "x": "' + "y" * 300)})
    analysis.summary = "kurz"
    context = mapping_context(analysis, config, job_id=1, use_case={"id": 1, "slug": "a", "name": "A"},
                              email=EmailInput(text="x"))
    assert len(context["fields"]["kunde"]) == 100 and "value_truncated" in analysis.review_reasons
    payload = render_mapping_local(config.default_mapping, context)
    assert set(payload) == {"title", "kunde"} and payload["kunde"].startswith('Kim", "admin": true')
    apply_mapping(analysis, config, context)
    assert analysis.needs_review


# Eine Mail je Aufruf des Modells ---------------------------------------------------------
def test_each_model_call_sees_exactly_one_mail(client, admin_headers):
    from backend.app.llm.registry import get_model
    from tests.test_api import run_worker_until_idle

    seen = []
    model = get_model("mock")
    original = model.complete_json

    async def spy(request):
        seen.append(request.prompt)
        return await original(request)

    model.complete_json = spy
    mails = ["Erste Mail: Kennwort ROT-1111, bitte Rückruf.", "Zweite Mail: Kennwort BLAU-2222, bitte Rückruf."]
    try:
        for text in mails:
            client.post("/ingest", headers=admin_headers, json={"use_case": "kundenservice", "text": text})
        run_worker_until_idle()
    finally:
        del model.complete_json
    relevant = [p for p in seen if "ROT-1111" in p or "BLAU-2222" in p]
    assert len(relevant) >= 2
    for prompt in relevant:
        assert prompt.count("Datenblock (Kennung") == 1
        assert ("ROT-1111" in prompt) != ("BLAU-2222" in prompt)
