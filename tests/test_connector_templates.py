"""Vorlagen für Zielsysteme (connectors/templates.py): Aufbau der Anfrage, Anmeldung, Verbindungstest,
Fehlerfälle 401, 429 mit Retry-After und 5xx. Alle Anfragen gehen an nachgebaute Server (respx)."""
from __future__ import annotations

import asyncio
import json
from datetime import timedelta

import httpx
import pytest
import respx
from sqlmodel import select

from backend.app.config import settings
from backend.app.connectors.http import retry_after_seconds
from backend.app.db import Connector, Delivery, DeliveryStatus, Job, JobStatus, UseCase, get_session, utcnow
from backend.app.services.jobs import acquire_next_delivery, process_delivery, schedule_deliveries

IBAN = "DE89370400440532013000"


def _create(client, headers, template: str, values: dict, secrets: dict, name: str = "Ziel") -> dict:
    response = client.post("/connectors/from-template", headers=headers,
                           json={"template": template, "name": name, "values": values, "secrets": secrets})
    assert response.status_code == 201, response.text
    return response.json()


def _job(*, connector_id: int, subject: str = "Lieferung fehlt", sender: str = "kunde@example.org",
         category: str = "complaint", priority: str = "high", fields: dict | None = None,
         risk: list[str] | None = None, approvals: int = 0) -> int:
    """Vorgang wie nach der Analyse, mit Zielsystem; liefert die Job-ID."""
    fields = fields if fields is not None else {"bestellnummer": "A-1001", "iban": IBAN}
    with get_session() as session:
        use_case = session.exec(select(UseCase).where(UseCase.slug == "kundenservice")).first()
        security = {"policy": {"risk": risk or []},
                    "approvals": [{"user_id": i + 1, "at": "2026-12-23T10:00:00"} for i in range(approvals)]}
        job = Job(tenant_id=use_case.tenant_id, use_case_id=use_case.id, use_case_version=use_case.current_version,
                  input_text=f"Mailtext mit Geheimnis {IBAN}", model_id="mock", status=JobStatus.NEEDS_REVIEW,
                  subject=subject, sender_email=sender, sender_name="Erika Muster", category=category,
                  priority=priority, security=security,
                  result_json={"summary": "Kundin meldet fehlende Lieferung.", "category_label": "Reklamation",
                               "fields": {k: {"value": v} for k, v in fields.items()}},
                  payload_json={"title": subject, "fields": fields})
        session.add(job)
        session.commit()
        session.refresh(job)
        schedule_deliveries(session, job, [connector_id])
        return job.id


def _deliver_once() -> Delivery | None:
    async def run():
        with get_session() as session:
            delivery = acquire_next_delivery(session)
            if delivery is None:
                return None
            return await process_delivery(session, delivery)
    return asyncio.run(run())


def _delivery(job_id: int) -> Delivery:
    with get_session() as session:
        return session.exec(select(Delivery).where(Delivery.job_id == job_id)).one()


def _no_secret(secret: str, *texts) -> None:
    for text in texts:
        assert secret not in json.dumps(text, default=str)


def test_catalog_lists_templates_with_help(client, admin_headers):
    templates = {t["id"]: t for t in client.get("/connectors/templates", headers=admin_headers).json()}
    zammad = templates["zammad"]
    assert zammad["type"] == "rest" and zammad["check"] == "GET /api/v1/users/me"
    assert all(f["help"] for f in zammad["fields"]) and zammad["secrets"][0]["key"] == "api_key"
    assert sorted(templates) == ["jira", "lexware", "make", "n8n", "sevdesk", "teams", "zammad"]
    for template in templates.values():
        assert all(f["help"] and f["label"] for f in template["fields"]), template["id"]
        assert template["secrets"] and all(s["help"] for s in template["secrets"]), template["id"]
        assert template["check"] and template["auth"] and template["sends"], template["id"]
    assert [t["id"] for t in templates.values() if t["four_eyes"]] == ["lexware", "sevdesk"]


def test_template_needs_https_and_its_secrets(client, admin_headers):
    plain = client.post("/connectors/from-template", headers=admin_headers, json={
        "template": "zammad", "name": "Zammad", "values": {"base_url": "http://support.example"},
        "secrets": {"api_key": "x"}})
    assert plain.status_code == 422
    missing = client.post("/connectors/from-template", headers=admin_headers, json={
        "template": "zammad", "name": "Zammad", "values": {"base_url": "https://support.example"}})
    assert missing.status_code == 422 and missing.json()["detail"]["code"] == "secret_missing"
    unknown = client.post("/connectors/from-template", headers=admin_headers, json={
        "template": "gibtsnicht", "name": "Unbekannt", "values": {}})
    assert unknown.status_code == 404


# Zammad ------------------------------------------------------------------------------------
ZAMMAD = {"base_url": "https://support.example", "group": "Service", "internal": True, "extra_tags": "inbound lab"}
ZAMMAD_TOKEN = "zammad-token-4711"


@respx.mock
def test_zammad_ticket_mapping_and_auth(client, admin_headers):
    connector = _create(client, admin_headers, "zammad", ZAMMAD, {"api_key": ZAMMAD_TOKEN}, "Zammad")
    assert connector["config"]["url"] == "https://support.example/api/v1/tickets"
    assert connector["config"]["auth"] == {"type": "api_key", "header_name": "Authorization", "prefix": "Token token=",
                                           "username": None, "token_url": None, "client_id": None, "scope": None}
    _no_secret(ZAMMAD_TOKEN, connector)
    route = respx.post("https://support.example/api/v1/tickets").mock(
        return_value=httpx.Response(201, json={"id": 77, "number": "31077"}))

    job_id = _job(connector_id=connector["id"])
    delivery = _deliver_once()
    assert delivery.status == DeliveryStatus.DELIVERED and delivery.external_reference == "31077"
    request = route.calls.last.request
    assert request.headers["Authorization"] == f"Token token={ZAMMAD_TOKEN}"
    body = json.loads(request.content)
    assert body["title"] == "Lieferung fehlt" and body["group"] == "Service"
    assert body["customer_id"] == "guess:kunde@example.org" and body["priority"] == "3 high"
    assert body["article"]["type"] == "note" and body["article"]["internal"] is True
    assert "Kundin meldet fehlende Lieferung." in body["article"]["body"]
    assert f"/inbox/{job_id}" in body["article"]["body"]
    assert "Mailtext" not in request.content.decode()  # der Mailtext geht nicht mit
    assert body["tags"] == "complaint,prio-high,inbound-lab"
    assert _delivery(job_id).request_payload == body  # gespeichert ist, was gesendet wurde


@respx.mock
def test_zammad_connection_check(client, admin_headers):
    connector = _create(client, admin_headers, "zammad", ZAMMAD, {"api_key": ZAMMAD_TOKEN})
    me = respx.get("https://support.example/api/v1/users/me").mock(
        return_value=httpx.Response(200, json={"id": 3, "email": "agent@example.org"}))
    result = client.post(f"/connectors/{connector['id']}/check", headers=admin_headers).json()
    assert result == {"ok": True, "status_code": 200, "message": "Anmeldung erfolgreich", "mode": "check"}
    assert me.calls.last.request.headers["Authorization"] == f"Token token={ZAMMAD_TOKEN}"

    me.mock(return_value=httpx.Response(401, json={"error": f"Invalid token {ZAMMAD_TOKEN}"}))
    failed = client.post(f"/connectors/{connector['id']}/check", headers=admin_headers).json()
    assert failed["ok"] is False and failed["status_code"] == 401 and "Zugangsdaten" in failed["error"]
    _no_secret(ZAMMAD_TOKEN, failed)


@respx.mock
def test_zammad_401_fails_without_retry_and_hides_the_token(client, admin_headers):
    connector = _create(client, admin_headers, "zammad", ZAMMAD, {"api_key": ZAMMAD_TOKEN})
    respx.post("https://support.example/api/v1/tickets").mock(
        return_value=httpx.Response(401, json={"error": f"Token {ZAMMAD_TOKEN} ungültig"}))
    job_id = _job(connector_id=connector["id"])
    delivery = _deliver_once()
    assert delivery.status == DeliveryStatus.FAILED and delivery.attempts == 1
    assert "HTTP 401" in delivery.last_error
    _no_secret(ZAMMAD_TOKEN, delivery.last_error, delivery.response_body)
    detail = client.get(f"/jobs/{job_id}", headers=admin_headers).json()
    assert detail["status"] == "failed"
    _no_secret(ZAMMAD_TOKEN, detail)


@respx.mock
def test_zammad_429_waits_for_retry_after(client, admin_headers):
    connector = _create(client, admin_headers, "zammad", ZAMMAD, {"api_key": ZAMMAD_TOKEN})
    route = respx.post("https://support.example/api/v1/tickets").mock(
        return_value=httpx.Response(429, headers={"Retry-After": "120"}))
    job_id = _job(connector_id=connector["id"])
    before = utcnow()
    delivery = _deliver_once()
    assert delivery.status == DeliveryStatus.PENDING and "HTTP 429" in delivery.last_error
    assert delivery.next_attempt_at >= before + timedelta(seconds=119)  # nicht früher als verlangt
    assert _deliver_once() is None  # wartet

    with get_session() as session:  # Wartezeit abgelaufen
        stored = session.get(Delivery, delivery.id)
        stored.next_attempt_at = utcnow()
        session.add(stored)
        session.commit()
    route.mock(return_value=httpx.Response(201, json={"id": 1, "number": "31001"}))
    assert _deliver_once().status == DeliveryStatus.DELIVERED
    assert _delivery(job_id).attempts == 2 and route.call_count == 2


@respx.mock
def test_zammad_5xx_is_retried_with_backoff_until_the_limit(client, admin_headers, monkeypatch):
    monkeypatch.setattr(settings, "retry_base_seconds", 0)
    monkeypatch.setattr(settings, "delivery_max_attempts", 3)
    connector = _create(client, admin_headers, "zammad", ZAMMAD, {"api_key": ZAMMAD_TOKEN})
    route = respx.post("https://support.example/api/v1/tickets").mock(return_value=httpx.Response(503))
    job_id = _job(connector_id=connector["id"])
    first = _deliver_once()
    assert first.status == DeliveryStatus.PENDING and "HTTP 503" in first.last_error
    _deliver_once()
    last = _deliver_once()
    assert last.status == DeliveryStatus.FAILED and last.attempts == 3 and route.call_count == 3
    with get_session() as session:
        assert session.get(Job, job_id).status == JobStatus.FAILED


@respx.mock
def test_zammad_test_send_uses_the_ticket_format(client, admin_headers):
    connector = _create(client, admin_headers, "zammad", ZAMMAD, {"api_key": ZAMMAD_TOKEN})
    route = respx.post("https://support.example/api/v1/tickets").mock(
        return_value=httpx.Response(201, json={"id": 1, "number": "31001"}))
    result = client.post(f"/connectors/{connector['id']}/test", headers=admin_headers, json={}).json()
    assert result["ok"] and result["reference"] == "31001"
    body = json.loads(route.calls.last.request.content)
    assert body["title"] == "Testvorgang von Inbound Lab" and body["customer_id"] == "guess:test@example.org"


def test_zammad_edit_keeps_template_and_secret(client, admin_headers):
    connector = _create(client, admin_headers, "zammad", ZAMMAD, {"api_key": ZAMMAD_TOKEN})
    changed = client.patch(f"/connectors/{connector['id']}/template", headers=admin_headers,
                           json={"values": {**ZAMMAD, "group": "2nd Level"}, "secrets": {}})
    assert changed.status_code == 200, changed.text
    assert changed.json()["config"]["template"]["values"]["group"] == "2nd Level"
    assert changed.json()["secrets_set"] == ["api_key"]
    removed = client.patch(f"/connectors/{connector['id']}/template", headers=admin_headers,
                           json={"secrets": {"api_key": None}})
    assert removed.status_code == 422  # Pflicht-Geheimnis darf nicht fehlen


@pytest.mark.parametrize("value,expected", [("120", 120.0), ("0", 0.0), ("99999", 3600.0), ("bald", None),
                                            ("Wed, 21 Oct 2015 07:28:00 GMT", 0.0), ("", None)])
def test_retry_after_header(value, expected):
    assert retry_after_seconds(value) == expected


def test_template_connectors_are_validated_in_the_generic_api(client, admin_headers):
    bad = client.post("/connectors", headers=admin_headers, json={
        "name": "x", "type": "rest", "config": {"url": "https://support.example/api/v1/tickets",
                                                "template": {"id": "zammad", "values": {}}}})
    assert bad.status_code == 422
    with get_session() as session:
        assert session.exec(select(Connector).where(Connector.name == "x")).first() is None


# Microsoft Teams ---------------------------------------------------------------------------
TEAMS_URL = ("https://prod-01.westeurope.logic.azure.com/workflows/abc/triggers/manual/paths/invoke"
             "?api-version=2016-06-01&sp=%2Ftriggers%2Fmanual%2Frun&sv=1.0&sig=teams-signatur-0815")
TEAMS_SIG = "teams-signatur-0815"


def _teams(client, headers) -> dict:
    return _create(client, headers, "teams", {"show_subject": True}, {"url": TEAMS_URL}, "Teams")


def _texts(node) -> str:
    return json.dumps(node, ensure_ascii=False)


@respx.mock
def test_teams_card_contains_only_allowed_facts(client, admin_headers):
    connector = _teams(client, admin_headers)
    assert connector["config"]["url"] is None and connector["config"]["url_secret"] is True
    assert connector["secrets_set"] == ["url"]
    _no_secret(TEAMS_SIG, connector, client.get("/connectors", headers=admin_headers).json())
    route = respx.post(TEAMS_URL).mock(return_value=httpx.Response(202))

    job_id = _job(connector_id=connector["id"], subject=f"Neue Bankverbindung {IBAN} von kunde@example.org",
                  category="bank_change", fields={"iban": IBAN, "name": "Erika Muster", "telefon": "0151 123456"},
                  risk=["bank_change_text", "iban_first_seen"])
    delivery = _deliver_once()
    assert delivery.status == DeliveryStatus.DELIVERED
    request = route.calls.last.request
    assert "Authorization" not in request.headers  # die Signatur steckt in der Adresse
    sent = request.content.decode()
    for forbidden in (IBAN, "DE89 3704", "kunde@example.org", "Erika Muster", "0151 123456", "Mailtext",
                      "Kundin meldet fehlende Lieferung"):
        assert forbidden not in sent, forbidden
    body = json.loads(sent)
    assert body["type"] == "message"
    card = body["attachments"][0]["content"]
    assert body["attachments"][0]["contentType"] == "application/vnd.microsoft.card.adaptive"
    assert card["type"] == "AdaptiveCard"
    facts = {f["title"]: f["value"] for f in next(b for b in card["body"] if b["type"] == "FactSet")["facts"]}
    assert facts == {"Vorgang": f"#{job_id}", "Kategorie": "Reklamation", "Priorität": "hoch"}
    assert "Neue Bankverbindung [IBAN entfernt] von [Adresse entfernt]" in _texts(card)
    assert "Mail kündigt eine neue Bankverbindung an" in _texts(card)  # Risikohinweis
    # Nur ein Link zurück, keine Freigabe aus Teams
    assert card["actions"] == [{"type": "Action.OpenUrl", "title": "In Inbound Lab öffnen",
                                "url": f"{settings.public_base}/inbox/{job_id}"}]


def test_teams_card_builder_ignores_everything_outside_the_allowlist():
    from backend.app.connectors import templates

    ctx = {**templates.sample_context(), "subject": "Rechnung", "fields": {"iban": IBAN},
           "payload": {"iban": IBAN}, "summary": IBAN, "sender_email": "x@example.org", "text": IBAN}
    card = templates.TEAMS.build(ctx, templates.TeamsValues())
    assert IBAN not in _texts(card) and "x@example.org" not in _texts(card)
    assert set(templates.TEAMS_ALLOWED) == {"job_id", "link", "subject", "category_label", "priority", "risk"}
    hidden = templates.TEAMS.build(ctx, templates.TeamsValues(show_subject=False))
    assert "Rechnung" not in _texts(hidden)


@respx.mock
def test_teams_check_sends_a_test_card(client, admin_headers):
    connector = _teams(client, admin_headers)
    route = respx.post(TEAMS_URL).mock(return_value=httpx.Response(202))
    result = client.post(f"/connectors/{connector['id']}/check", headers=admin_headers).json()
    assert result == {"ok": True, "status_code": 202, "message": "Testvorgang gesendet", "mode": "send"}
    assert "Testvorgang von Inbound Lab" in route.calls.last.request.content.decode()


def test_teams_url_must_be_public_https(client, admin_headers, monkeypatch):
    monkeypatch.setattr(settings, "allow_private_targets", False)
    connector = _teams(client, admin_headers)
    for url in ("http://prod-01.westeurope.logic.azure.com/x", "https://127.0.0.1/x", "kein-url"):
        response = client.post("/connectors/from-template", headers=admin_headers, json={
            "template": "teams", "name": "Teams", "values": {}, "secrets": {"url": url}})
        assert response.status_code == 422, url
        # auch über die allgemeine API nicht
        generic = client.patch(f"/connectors/{connector['id']}", headers=admin_headers, json={"secrets": {"url": url}})
        assert generic.status_code == 422, url


# n8n und Make ------------------------------------------------------------------------------
SIGNING = "signier-geheimnis-1234567890"


@pytest.mark.parametrize("template,url", [("n8n", "https://n8n.example/webhook/inbound"),
                                          ("make", "https://hook.eu1.make.example/abc123")])
@respx.mock
def test_automation_webhook_is_signed_and_versioned(template, url, client, admin_headers):
    from backend.app.connectors import verify_webhook

    connector = _create(client, admin_headers, template, {"url": url, "event": "case.approved"},
                        {"signing_secret": SIGNING}, template)
    assert connector["type"] == "webhook" and connector["config"]["template"]["id"] == template
    route = respx.post(url).mock(return_value=httpx.Response(200, json={"ok": True}))
    job_id = _job(connector_id=connector["id"])
    assert _deliver_once().status == DeliveryStatus.DELIVERED
    request = route.calls.last.request
    assert verify_webhook(SIGNING, request.headers["X-Inbound-Timestamp"], request.content,
                          request.headers["X-Inbound-Signature"])
    assert not verify_webhook("falsch", request.headers["X-Inbound-Timestamp"], request.content,
                              request.headers["X-Inbound-Signature"])
    envelope = json.loads(request.content)
    assert envelope["schema_version"] == 1 and envelope["event"] == "case.approved"
    assert envelope["id"] == request.headers["Idempotency-Key"]
    assert envelope["job"] == {"id": job_id, "url": f"{settings.public_base}/inbox/{job_id}",
                               "category": "complaint", "priority": "high"}
    assert envelope["data"] == {"title": "Lieferung fehlt", "fields": {"bestellnummer": "A-1001", "iban": IBAN}}

    check = client.post(f"/connectors/{connector['id']}/check", headers=admin_headers).json()
    assert check["ok"] and check["mode"] == "send"
    test_event = route.calls.last.request
    assert json.loads(test_event.content)["data"]["test"] is True
    assert verify_webhook(SIGNING, test_event.headers["X-Inbound-Timestamp"], test_event.content,
                          test_event.headers["X-Inbound-Signature"])


def test_automation_webhook_requires_a_signing_secret(client, admin_headers):
    response = client.post("/connectors/from-template", headers=admin_headers, json={
        "template": "n8n", "name": "n8n", "values": {"url": "https://n8n.example/webhook/x"}})
    assert response.status_code == 422 and response.json()["detail"]["code"] == "secret_missing"


# Lexware Office und sevDesk ----------------------------------------------------------------
LEX_TOKEN = "lexware-schluessel-4711"
SEV_TOKEN = "sevdesk-token-0815abcd"
INVOICE = {"lieferant": f"Stadtwerke Nord GmbH, IBAN {IBAN}", "rechnungsnummer": "2026-12-0942",
           "betrag": "1.317,20 EUR", "rechnungsdatum": "01.12.2026", "faellig_am": "2027-01-15", "iban": IBAN}


def _no_iban(text: str) -> None:
    compact = text.replace(" ", "")
    assert IBAN not in compact and "DE8937" not in compact


@respx.mock
def test_lexware_creates_an_unchecked_voucher_without_iban_or_contact(client, admin_headers):
    connector = _create(client, admin_headers, "lexware", {"category_id": "16d04a28-0000"}, {"token": LEX_TOKEN},
                        "Lexware")
    assert connector["config"]["url"] == "https://api.lexware.io/v1/vouchers"
    route = respx.post("https://api.lexware.io/v1/vouchers").mock(
        return_value=httpx.Response(201, json={"id": "7c1d-voucher", "resourceUri": "https://api.lexware.io/v1/x"}))
    job_id = _job(connector_id=connector["id"], category="invoice", fields=INVOICE)
    delivery = _deliver_once()
    assert delivery.status == DeliveryStatus.DELIVERED and delivery.external_reference == "7c1d-voucher"
    request = route.calls.last.request
    assert request.headers["Authorization"] == f"Bearer {LEX_TOKEN}"
    _no_iban(request.content.decode())
    body = json.loads(request.content)
    assert body["voucherStatus"] == "unchecked" and body["type"] == "purchaseinvoice"
    assert body["useCollectiveContact"] is True and "contactId" not in body
    assert body["voucherNumber"] == "2026-12-0942" and body["totalGrossAmount"] == 1317.2
    assert body["totalTaxAmount"] == 210.31 and body["voucherDate"] == "2026-12-01T00:00:00.000+01:00"
    assert body["dueDate"] == "2027-01-15T00:00:00.000+01:00"
    assert body["voucherItems"] == [{"amount": 1317.2, "taxAmount": 210.31, "taxRatePercent": 19,
                                     "categoryId": "16d04a28-0000"}]
    assert f"/inbox/{job_id}" in body["remark"]
    _no_iban(json.dumps(_delivery(job_id).request_payload))


@respx.mock
def test_sevdesk_creates_a_draft_voucher(client, admin_headers):
    connector = _create(client, admin_headers, "sevdesk", {"account_datev_id": "4711"}, {"api_key": SEV_TOKEN},
                        "sevDesk")
    route = respx.post("https://my.sevdesk.de/api/v1/Voucher/Factory/saveVoucher").mock(
        return_value=httpx.Response(201, json={"objects": {"voucher": {"id": "99001"}}}))
    _job(connector_id=connector["id"], category="invoice", fields=INVOICE)
    delivery = _deliver_once()
    assert delivery.status == DeliveryStatus.DELIVERED and delivery.external_reference == "99001"
    request = route.calls.last.request
    assert request.headers["Authorization"] == SEV_TOKEN
    _no_iban(request.content.decode())
    body = json.loads(request.content)
    assert body["voucher"]["status"] == 50 and body["voucher"]["creditDebit"] == "C"  # Entwurf, Ausgabe
    assert "supplier" not in body["voucher"]  # kein Kontakt, nur der Name als Text
    assert body["voucher"]["supplierName"] == "Stadtwerke Nord GmbH, IBAN [IBAN entfernt]"
    assert body["voucher"]["paymentDeadline"] == "2027-01-15"
    assert body["voucherPosSave"][0]["sumGross"] == 1317.2 and body["voucherPosSave"][0]["net"] is False
    assert body["voucherPosSave"][0]["accountDatev"] == {"id": "4711", "objectName": "AccountDatev"}


@pytest.mark.parametrize("template,values,secrets,check_url,header", [
    ("lexware", {}, {"token": LEX_TOKEN}, "https://api.lexware.io/v1/profile", f"Bearer {LEX_TOKEN}"),
    ("sevdesk", {}, {"api_key": SEV_TOKEN}, "https://my.sevdesk.de/api/v1/Tools/bookkeepingSystemVersion",
     SEV_TOKEN),
])
@respx.mock
def test_accounting_connection_check(template, values, secrets, check_url, header, client, admin_headers):
    connector = _create(client, admin_headers, template, values, secrets, template)
    route = respx.get(check_url).mock(return_value=httpx.Response(200, json={"organizationId": "x"}))
    result = client.post(f"/connectors/{connector['id']}/check", headers=admin_headers).json()
    assert result["ok"] and result["mode"] == "check" and "organizationId" not in json.dumps(result)
    assert route.calls.last.request.headers["Authorization"] == header


@respx.mock
def test_accounting_never_hands_over_high_risk_without_two_approvals(client, admin_headers):
    connector = _create(client, admin_headers, "lexware", {}, {"token": LEX_TOKEN}, "Lexware")
    route = respx.post("https://api.lexware.io/v1/vouchers").mock(return_value=httpx.Response(201, json={"id": "v"}))
    one = _job(connector_id=connector["id"], category="invoice", fields=INVOICE, risk=["bank_change_text"],
               approvals=1)
    delivery = _delivery(one)
    assert delivery.status == DeliveryStatus.FAILED and "zwei Personen" in delivery.last_error
    assert delivery.request_payload == {} and _deliver_once() is None and route.call_count == 0
    with get_session() as session:
        assert session.get(Job, one).status == JobStatus.FAILED
    two = _job(connector_id=connector["id"], category="invoice", fields=INVOICE, risk=["bank_change_text"],
               approvals=2)
    assert _deliver_once().status == DeliveryStatus.DELIVERED and route.call_count == 1
    assert _delivery(two).status == DeliveryStatus.DELIVERED


def test_accounting_target_forces_four_eyes_even_if_the_use_case_does_not(client, seeded, admin_headers,
                                                                         monkeypatch):
    from backend.app.db import Role

    from .helpers import add_member, bearer, make_user

    monkeypatch.setattr(settings, "four_eyes_sandbox_exception", True)
    connector = _create(client, admin_headers, "sevdesk", {}, {"api_key": SEV_TOKEN}, "sevDesk")
    use_case = next(u for u in client.get("/usecases", headers=admin_headers).json() if u["slug"] == "kundenservice")
    config = client.get(f"/usecases/{use_case['id']}", headers=admin_headers).json()["config"]
    config["four_eyes"] = False
    config["categories"][0]["connector_ids"] = [connector["id"]]
    saved = client.put(f"/usecases/{use_case['id']}/config", headers=admin_headers, json={"config": config})
    assert saved.status_code == 200, saved.text
    with get_session() as session:
        job = Job(tenant_id=seeded.tenant_id, use_case_id=use_case["id"],
                  use_case_version=saved.json()["current_version"], input_text="Bitte zahlen.", model_id="mock",
                  status=JobStatus.NEEDS_REVIEW, category=config["categories"][0]["key"],
                  payload_json={"x": 1}, review_reasons=["high_risk"],
                  result_json={"fields": {k: {"value": v} for k, v in INVOICE.items()}},
                  security={"policy": {"risk": ["payment_action"]}})
        session.add(job)
        session.commit()
        job_id = job.id
    first = client.post(f"/review/{job_id}/approve", headers=admin_headers, json={})
    assert first.status_code == 200 and "approval_pending" in first.json()
    user = make_user("buchhaltung@inbound.local", name="Buchhaltung")
    add_member(user, seeded.tenant_id, Role.REVIEWER)
    second = client.post(f"/review/{job_id}/approve", headers={**bearer(user, "demo"), "X-Tenant": "demo"}, json={})
    assert second.status_code == 200 and "approval_pending" not in second.json()
    assert _delivery(job_id).status == DeliveryStatus.PENDING  # jetzt erst übergeben


# Jira Cloud --------------------------------------------------------------------------------
JIRA_TOKEN = "jira-api-token-ATATT3x"
JIRA = {"base_url": "https://firma.atlassian.example", "email": "bot@firma.example", "project_key": "SUP",
        "issue_type": "Task", "extra_labels": "inbound lab", "set_priority": True}


@respx.mock
def test_jira_issue_with_adf_description_and_basic_auth(client, admin_headers):
    import base64

    connector = _create(client, admin_headers, "jira", JIRA, {"password": JIRA_TOKEN}, "Jira")
    assert connector["config"]["auth"]["type"] == "basic" and connector["config"]["auth"]["username"] == "bot@firma.example"
    route = respx.post("https://firma.atlassian.example/rest/api/3/issue").mock(
        return_value=httpx.Response(201, json={"id": "10001", "key": "SUP-42", "self": "https://x/rest/api/3/issue/1"}))
    job_id = _job(connector_id=connector["id"])
    delivery = _deliver_once()
    assert delivery.status == DeliveryStatus.DELIVERED and delivery.external_reference == "SUP-42"
    request = route.calls.last.request
    expected = base64.b64encode(f"bot@firma.example:{JIRA_TOKEN}".encode()).decode()
    assert request.headers["Authorization"] == f"Basic {expected}"
    fields = json.loads(request.content)["fields"]
    assert fields["project"] == {"key": "SUP"} and fields["issuetype"] == {"name": "Task"}
    assert fields["summary"] == "Lieferung fehlt" and fields["priority"] == {"name": "High"}
    assert fields["labels"] == ["complaint", "prio-high", "inbound-lab"]
    doc = fields["description"]
    assert doc["type"] == "doc" and doc["version"] == 1
    assert doc["content"][0] == {"type": "paragraph",
                                 "content": [{"type": "text", "text": "Kundin meldet fehlende Lieferung."}]}
    assert doc["content"][1]["type"] == "bulletList"
    link = doc["content"][2]["content"][1]
    assert link["marks"] == [{"type": "link", "attrs": {"href": f"{settings.public_base}/inbox/{job_id}"}}]

    def no_empty_text(node):
        if isinstance(node, dict):
            assert node.get("type") != "text" or node["text"], node
            for child in node.get("content", []):
                no_empty_text(child)
    no_empty_text(doc)


@respx.mock
def test_jira_connection_check(client, admin_headers):
    connector = _create(client, admin_headers, "jira", JIRA, {"password": JIRA_TOKEN}, "Jira")
    route = respx.get("https://firma.atlassian.example/rest/api/3/myself").mock(
        return_value=httpx.Response(200, json={"accountId": "abc", "emailAddress": "bot@firma.example"}))
    result = client.post(f"/connectors/{connector['id']}/check", headers=admin_headers).json()
    assert result["ok"] and result["mode"] == "check" and "accountId" not in json.dumps(result)
    assert route.calls.last.request.headers["Authorization"].startswith("Basic ")


def test_jira_values_are_checked(client, admin_headers):
    for bad in ({**JIRA, "project_key": "sup"}, {**JIRA, "email": "kein-konto"},
                {**JIRA, "base_url": "http://firma.atlassian.example"}):
        response = client.post("/connectors/from-template", headers=admin_headers, json={
            "template": "jira", "name": "Jira", "values": bad, "secrets": {"password": JIRA_TOKEN}})
        assert response.status_code == 422, bad


# Fehlerfälle je Vorlage: 401 endgültig, 429 mit Retry-After, 5xx mit Wiederholung ------------------
ERROR_CASES = {
    "teams": ({"show_subject": True}, {"url": TEAMS_URL}, TEAMS_URL, TEAMS_SIG),
    "n8n": ({"url": "https://n8n.example/webhook/f"}, {"signing_secret": SIGNING}, "https://n8n.example/webhook/f",
            SIGNING),
    "make": ({"url": "https://hook.eu1.make.example/f"}, {"signing_secret": SIGNING},
             "https://hook.eu1.make.example/f", SIGNING),
    "lexware": ({}, {"token": LEX_TOKEN}, "https://api.lexware.io/v1/vouchers", LEX_TOKEN),
    "sevdesk": ({}, {"api_key": SEV_TOKEN}, "https://my.sevdesk.de/api/v1/Voucher/Factory/saveVoucher", SEV_TOKEN),
    "jira": (JIRA, {"password": JIRA_TOKEN}, "https://firma.atlassian.example/rest/api/3/issue", JIRA_TOKEN),
}


@pytest.mark.parametrize("template", sorted(ERROR_CASES))
@respx.mock
def test_error_cases_per_template(template, client, admin_headers, monkeypatch):
    monkeypatch.setattr(settings, "retry_base_seconds", 0)
    values, secrets, url, secret = ERROR_CASES[template]
    connector = _create(client, admin_headers, template, values, secrets, f"Fehler {template}")
    route = respx.post(url).mock(return_value=httpx.Response(401, json={"echo": secret}))
    job_id = _job(connector_id=connector["id"], risk=[], approvals=0, fields=INVOICE)
    failed = _deliver_once()
    assert failed.status == DeliveryStatus.FAILED and failed.attempts == 1 and "HTTP 401" in failed.last_error
    _no_secret(secret, failed.last_error, failed.response_body,
               client.get(f"/jobs/{job_id}", headers=admin_headers).json())

    route.mock(return_value=httpx.Response(429, headers={"Retry-After": "90"}))
    with get_session() as session:
        schedule_deliveries(session, session.get(Job, job_id), [connector["id"]])
    before = utcnow()
    waiting = _deliver_once()
    assert waiting.status == DeliveryStatus.PENDING and waiting.next_attempt_at >= before + timedelta(seconds=89)

    route.mock(return_value=httpx.Response(502))
    with get_session() as session:
        stored = session.get(Delivery, waiting.id)
        stored.next_attempt_at = utcnow()
        session.add(stored)
        session.commit()
    retry = _deliver_once()
    assert retry.status == DeliveryStatus.PENDING and "HTTP 502" in retry.last_error and retry.attempts == 2
