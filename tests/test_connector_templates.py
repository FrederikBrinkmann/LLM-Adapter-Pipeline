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
