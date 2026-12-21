from __future__ import annotations

import asyncio
import json

import httpx
import respx
from sqlmodel import select

from backend.app.connectors import verify_webhook
from backend.app.db import Job, Tenant, get_session
from backend.app.demo.samples import SAMPLES
from worker.run_worker import run_once

from .conftest import PASSWORD, login

DEMO = "http://demo-target.test"


def run_worker_until_idle(limit: int = 20) -> None:
    for _ in range(limit):
        if not asyncio.run(run_once()):
            return


def _ingest(client, headers, slug, sample):
    body = {"use_case": slug, "text": sample["text"], "subject": sample["subject"],
            "sender_email": sample["sender_email"], "sender_name": sample["sender_name"]}
    response = client.post("/ingest", json=body, headers=headers)
    assert response.status_code == 202, response.text
    return response.json()["job_id"]


def _created_record(request: httpx.Request) -> httpx.Response:
    return httpx.Response(201, json={"id": 42, "collection": request.url.path.split("/")[2]})


# Anmeldung und Rechte ------------------------------------------------------------------
def test_login_and_me(client, seeded):
    assert client.post("/auth/login", json={"email": "demo@inbound.local", "password": "falsch"}).status_code == 401
    headers = login(client, "demo@inbound.local")
    me = client.get("/auth/me", headers=headers).json()
    assert me["user"]["role"] == "admin"
    assert me["current_tenant"]["slug"] == "demo"
    assert "password_hash" not in me["user"]


def test_requires_auth(client, seeded):
    assert client.get("/usecases").status_code == 401
    assert client.get("/usecases", headers={"Authorization": "Bearer kaputt"}).status_code == 401


def test_superadmin_needs_tenant_header(client, seeded):
    headers = login(client, "admin@inbound.local")
    assert client.get("/usecases", headers=headers).status_code == 400
    assert len(client.get("/usecases", headers={**headers, "X-Tenant": "demo"}).json()) == 3


def test_reviewer_cannot_change_config(client, admin_headers):
    created = client.post("/users", headers=admin_headers,
                          json={"email": "pruefer@demo.local", "password": PASSWORD, "role": "reviewer"})
    assert created.status_code == 201, created.text
    reviewer = login(client, "pruefer@demo.local")
    assert client.get("/usecases", headers=reviewer).status_code == 200
    assert client.post("/connectors", headers=reviewer,
                       json={"name": "x", "type": "demo", "config": {"collection": "x"}}).status_code == 403
    assert client.get("/api-keys", headers=reviewer).status_code == 403


def test_tenant_isolation(client, superadmin_headers, admin_headers):
    other = client.post("/tenants", headers=superadmin_headers, json={
        "name": "Andere AG", "slug": "andere", "admin_email": "chef@andere.local", "admin_password": PASSWORD})
    assert other.status_code == 201, other.text
    other_headers = login(client, "chef@andere.local")
    assert client.get("/usecases", headers=other_headers).json() == []
    demo_uc = client.get("/usecases", headers=admin_headers).json()[0]
    assert client.get(f"/usecases/{demo_uc['id']}", headers=other_headers).status_code == 404
    job_id = _ingest(client, admin_headers, "kundenservice", SAMPLES["kundenservice"][0])
    assert client.get(f"/jobs/{job_id}", headers=other_headers).status_code == 404
    connectors = client.get("/connectors", headers=admin_headers).json()
    config = client.get(f"/usecases/{demo_uc['id']}", headers=admin_headers).json()["config"]
    # Fremder Mandant darf keine Konnektoren anderer Mandanten verdrahten
    new_uc = client.post("/usecases", headers=other_headers, json={"name": "Klau", "config": config})
    assert new_uc.status_code == 422, new_uc.text
    assert connectors


def test_api_key_ingest_and_revoke(client, admin_headers):
    created = client.post("/api-keys", headers=admin_headers, json={"name": "Shop"}).json()
    raw = created["key"]
    assert raw.startswith("ilab_")
    assert "key" not in client.get("/api-keys", headers=admin_headers).json()[0]
    key_headers = {"X-API-Key": raw}
    job_id = _ingest(client, key_headers, "kundenservice", SAMPLES["kundenservice"][2])
    assert client.get(f"/jobs/{job_id}", headers=key_headers).status_code == 200
    assert client.get("/usecases", headers=key_headers).status_code == 403  # nur Ingest und Status
    client.delete(f"/api-keys/{created['id']}", headers=admin_headers)
    assert client.post("/ingest", headers=key_headers, json={"use_case": "kundenservice", "text": "x"}).status_code == 401


# Ablauf --------------------------------------------------------------------------------
@respx.mock
def test_auto_delivery_to_demo_target(client, admin_headers):
    route = respx.post(f"{DEMO}/collections/schaeden/records").mock(side_effect=_created_record)
    job_id = _ingest(client, admin_headers, "versicherung-schaden", SAMPLES["versicherung-schaden"][0])
    run_worker_until_idle()
    job = client.get(f"/jobs/{job_id}", headers=admin_headers).json()
    assert job["status"] == "delivered", job
    assert job["category"] == "damage" and job["priority"] == "high"
    delivery = job["deliveries"][0]
    assert delivery["status"] == "delivered" and delivery["external_reference"] == "42"
    sent = json.loads(route.calls.last.request.content)
    assert sent["policy_number"] == "VS-482913" and sent["amount"] == 4800
    assert route.calls.last.request.headers["Idempotency-Key"] == delivery["idempotency_key"]
    with get_session() as session:
        namespace = session.exec(select(Tenant).where(Tenant.slug == "demo")).one().demo_namespace
    assert namespace.startswith("ns_")  # eigener Namensraum, nicht das Kürzel
    assert route.calls.last.request.headers["X-Tenant"] == namespace


@respx.mock
def test_review_correct_and_approve(client, admin_headers):
    respx.post(f"{DEMO}/collections/schaeden/records").mock(side_effect=_created_record)
    job_id = _ingest(client, admin_headers, "versicherung-schaden", SAMPLES["versicherung-schaden"][2])
    run_worker_until_idle()
    queue = client.get("/review", headers=admin_headers).json()
    assert [j["id"] for j in queue] == [job_id]
    assert queue[0]["missing_fields"] == ["policy_number"]
    assert client.post(f"/review/{job_id}/approve", headers=admin_headers).status_code == 409
    fixed = client.patch(f"/review/{job_id}", headers=admin_headers, json={"fields": {"policy_number": "VS-555001"}})
    assert fixed.status_code == 200, fixed.text
    detail = fixed.json()
    assert detail["missing_fields"] == []
    assert detail["result"]["fields"]["policy_number"]["corrected"] is True
    assert detail["payload"]["policy_number"] == "VS-555001"
    approved = client.post(f"/review/{job_id}/approve", headers=admin_headers)
    assert approved.status_code == 200, approved.text
    run_worker_until_idle()
    assert client.get(f"/jobs/{job_id}", headers=admin_headers).json()["status"] == "delivered"
    uc_id = detail["use_case_id"]
    stats = client.get(f"/usecases/{uc_id}/stats", headers=admin_headers).json()
    assert stats["corrections"][0]["field"] == "policy_number"


def test_reject_and_reclassify(client, admin_headers):
    job_id = _ingest(client, admin_headers, "kundenservice", SAMPLES["kundenservice"][4])
    run_worker_until_idle()
    moved = client.post(f"/review/{job_id}/reclassify", headers=admin_headers, json={"category": "question"})
    assert moved.status_code == 200, moved.text
    assert moved.json()["category"] == "question"
    rejected = client.post(f"/review/{job_id}/reject", headers=admin_headers, json={"reason": "Spam"})
    assert rejected.json()["status"] == "rejected"


@respx.mock
def test_delivery_retries_then_succeeds(client, admin_headers):
    responses = iter([httpx.Response(503), httpx.Response(500), httpx.Response(201, json={"id": 7})])
    respx.post(f"{DEMO}/collections/tickets/records").mock(side_effect=lambda request: next(responses))
    job_id = _ingest(client, admin_headers, "kundenservice", SAMPLES["kundenservice"][0])
    run_worker_until_idle()
    job = client.get(f"/jobs/{job_id}", headers=admin_headers).json()
    assert job["status"] == "delivered"
    assert job["deliveries"][0]["attempts"] == 3


@respx.mock
def test_delivery_client_error_is_final_and_can_be_retried(client, admin_headers):
    route = respx.post(f"{DEMO}/collections/tickets/records").mock(return_value=httpx.Response(400, json={"e": 1}))
    job_id = _ingest(client, admin_headers, "kundenservice", SAMPLES["kundenservice"][0])
    run_worker_until_idle()
    job = client.get(f"/jobs/{job_id}", headers=admin_headers).json()
    assert job["status"] == "failed"
    delivery = job["deliveries"][0]
    assert delivery["status"] == "failed" and delivery["attempts"] == 1
    route.mock(return_value=httpx.Response(201, json={"id": 9}))
    client.post(f"/deliveries/{delivery['id']}/retry", headers=admin_headers)
    run_worker_until_idle()
    assert client.get(f"/jobs/{job_id}", headers=admin_headers).json()["status"] == "delivered"


@respx.mock
def test_webhook_connector_signs_payload(client, admin_headers):
    connector = client.post("/connectors", headers=admin_headers, json={
        "name": "Kundensystem", "type": "webhook", "config": {"url": "https://kunde.example/hook"},
        "secrets": {"signing_secret": "geheim123"}}).json()
    assert connector["secrets_set"] == ["signing_secret"]
    assert "geheim123" not in json.dumps(connector)
    route = respx.post("https://kunde.example/hook").mock(return_value=httpx.Response(204))
    result = client.post(f"/connectors/{connector['id']}/test", headers=admin_headers, json={}).json()
    assert result["ok"], result
    request = route.calls.last.request
    assert verify_webhook("geheim123", request.headers["X-Inbound-Timestamp"], request.content,
                          request.headers["X-Inbound-Signature"])
    assert not verify_webhook("falsch", request.headers["X-Inbound-Timestamp"], request.content,
                              request.headers["X-Inbound-Signature"])
    assert json.loads(request.content)["event"] == "case.created"


@respx.mock
def test_rest_connector_auth_and_reference(client, admin_headers):
    connector = client.post("/connectors", headers=admin_headers, json={
        "name": "ERP REST", "type": "rest",
        "config": {"url": "https://erp.example/api/orders", "auth": {"type": "api_key", "header_name": "X-Key"},
                   "reference_path": "data.order_no"},
        "secrets": {"api_key": "k-123"}}).json()
    route = respx.post("https://erp.example/api/orders").mock(
        return_value=httpx.Response(201, json={"data": {"order_no": "A-9"}}))
    result = client.post(f"/connectors/{connector['id']}/test", headers=admin_headers, json={}).json()
    assert result["ok"] and result["reference"] == "A-9"
    assert route.calls.last.request.headers["X-Key"] == "k-123"
    bad = client.post("/connectors", headers=admin_headers, json={
        "name": "x", "type": "rest", "config": {"url": "kein-url"}})
    assert bad.status_code == 422


def test_job_failure_retries_with_backoff(client, admin_headers, monkeypatch):
    from backend.app.llm.base import LLMError
    from backend.app.llm.providers import mock

    async def broken(config, request):
        raise LLMError("Modell nicht erreichbar")

    monkeypatch.setattr(mock, "complete_json", broken)
    job_id = _ingest(client, admin_headers, "kundenservice", SAMPLES["kundenservice"][0])
    run_worker_until_idle()
    job = client.get(f"/jobs/{job_id}", headers=admin_headers).json()
    assert job["status"] == "failed" and job["attempts"] == 4
    assert "nicht erreichbar" in job["error_message"]


# Use-Case-Verwaltung -----------------------------------------------------------------
def test_config_versions_and_dry_run(client, admin_headers):
    uc = next(u for u in client.get("/usecases", headers=admin_headers).json() if u["slug"] == "kundenservice")
    config = client.get(f"/usecases/{uc['id']}", headers=admin_headers).json()["config"]
    config["review_threshold"] = 0.99
    bad = dict(config, categories=[{"key": "Ungültig", "label": "x"}])
    response = client.put(f"/usecases/{uc['id']}/config", headers=admin_headers, json={"config": bad})
    assert response.status_code == 422 and response.json()["detail"]["errors"]
    saved = client.put(f"/usecases/{uc['id']}/config", headers=admin_headers, json={"config": config, "note": "strenger"})
    assert saved.json()["current_version"] == 2
    versions = client.get(f"/usecases/{uc['id']}/versions", headers=admin_headers).json()
    assert [v["version"] for v in versions] == [2, 1]
    sample = client.get(f"/usecases/{uc['id']}/samples", headers=admin_headers).json()[0]
    dry = client.post(f"/usecases/{uc['id']}/dry-run", headers=admin_headers, json=sample).json()
    assert dry["result"]["category"] == "shipment_status"
    assert "low_confidence" in dry["result"]["review_reasons"]  # Schwelle 0.99
    assert dry["payload"]["queue"] == "Versand"
    with get_session() as session:
        assert session.exec(select(Job)).first() is None  # Probelauf speichert nichts
    rendered = client.post("/usecases/render-mapping", headers=admin_headers,
                           json={"mapping": {"t": "{{ summary }}!"}, "context": dry["mapping_context"]}).json()
    assert rendered["payload"]["t"].endswith("!")


def test_old_jobs_keep_their_version(client, admin_headers):
    uc = next(u for u in client.get("/usecases", headers=admin_headers).json() if u["slug"] == "kundenservice")
    job_id = _ingest(client, admin_headers, "kundenservice", SAMPLES["kundenservice"][2])
    config = client.get(f"/usecases/{uc['id']}", headers=admin_headers).json()["config"]
    client.put(f"/usecases/{uc['id']}/config", headers=admin_headers, json={"config": config})
    with get_session() as session:
        assert session.get(Job, job_id).use_case_version == 1


def test_audit_log_records_actions(client, admin_headers):
    client.post("/api-keys", headers=admin_headers, json={"name": "Audit"})
    actions = [a["action"] for a in client.get("/audit", headers=admin_headers).json()]
    assert "api_key.created" in actions
    # Anmeldungen gehören keinem Mandanten: ein Mandanten-Admin sieht sie nicht
    assert "auth.login" not in actions

