"""Demo-Zielsystem: begrenzte Datensätze, Seiten statt ganzer Sammlungen, robuster Start."""
from __future__ import annotations

import importlib
import json

import httpx
import pytest
import respx
from fastapi.testclient import TestClient

from backend.app.config import settings

AUTH = {"Authorization": "Bearer t0k3n"}


@pytest.fixture
def target(tmp_path, monkeypatch):
    monkeypatch.setenv("DEMO_TARGET_TOKEN", "t0k3n")
    monkeypatch.setenv("DEMO_TARGET_DB", str(tmp_path / "store.sqlite3"))
    monkeypatch.setenv("DEMO_TARGET_DATA", str(tmp_path / "legacy.json"))
    monkeypatch.setenv("DEMO_TARGET_MAX_RECORDS", "5")
    import ticket_service.main as module

    module.reset_store()
    module = importlib.reload(module)
    yield module
    module.reset_store()
    monkeypatch.delenv("DEMO_TARGET_TOKEN")
    monkeypatch.delenv("DEMO_TARGET_MAX_RECORDS")
    importlib.reload(module)


def _post(api, body, tenant="ns_a", **headers):
    return api.post("/collections/tickets/records", content=body if isinstance(body, bytes) else json.dumps(body),
                    headers={**AUTH, "X-Tenant": tenant, "Content-Type": "application/json", **headers})


def test_payload_size_and_records_per_namespace_are_capped(target):
    with TestClient(target.app) as api:
        assert _post(api, {"x": "a" * 70_000}).status_code == 413
        for i in range(8):
            assert _post(api, {"n": i}).status_code == 201
        assert _post(api, {"n": 99}, tenant="ns_b").status_code == 201
        rows = api.get("/collections/tickets/records", params={"tenant": "ns_a"}, headers=AUTH).json()
        assert [r["data"]["n"] for r in rows] == [7, 6, 5, 4, 3]  # die ältesten sind weg
        assert api.get("/collections", params={"tenant": "ns_b"}, headers=AUTH).json() == [{"name": "tickets", "count": 1}]
        page = api.get("/collections/tickets/records", params={"tenant": "ns_a", "limit": 2, "offset": 2},
                       headers=AUTH).json()
        assert [r["data"]["n"] for r in page] == [5, 4]
        assert api.get("/collections/tickets/records", params={"tenant": "ns_a", "limit": 1000},
                       headers=AUTH).status_code == 422
        assert _post(api, {"n": 1}, **{"Idempotency-Key": "k1"}).status_code == 201
        assert _post(api, {"n": 1}, **{"Idempotency-Key": "k1"}).status_code == 200
        assert api.post("/collections/Böse/records", json={}, headers={**AUTH, "X-Tenant": "ns_a"}).status_code == 404
        rid = rows[0]["id"]
        for i in range(60):
            api.patch(f"/collections/tickets/records/{rid}", params={"tenant": "ns_a"}, json={"note": f"n{i}"},
                      headers=AUTH)
        notes = api.get(f"/collections/tickets/records/{rid}", params={"tenant": "ns_a"}, headers=AUTH).json()["notes"]
        assert len(notes) == 50 and notes[-1]["text"] == "n59"


def test_oversized_legacy_file_does_not_break_startup(target, tmp_path, monkeypatch):
    monkeypatch.setattr(target, "MAX_LEGACY_BYTES", 1_000)
    (tmp_path / "legacy.json").write_text(json.dumps({"records": [{"data": "x" * 2_000}]}))
    with TestClient(target.app) as api:
        assert api.get("/health").status_code == 200
        assert api.get("/collections", params={"tenant": "ns_a"}, headers=AUTH).json() == []
    assert not (tmp_path / "legacy.json").exists() and (tmp_path / "legacy.zu-gross").exists()


def test_small_legacy_file_is_imported_once(target, tmp_path):
    from datetime import datetime, timezone

    now = datetime.now(timezone.utc).isoformat()
    records = [{"id": i, "tenant": "ns_a", "collection": "tickets", "status": "neu", "idempotency_key": f"k{i}",
                "data": {"n": i}, "notes": [], "created_at": now, "updated_at": now} for i in range(3)]
    records.append({"tenant": "ns_a", "collection": "tickets", "data": {"n": "alt"}, "created_at": "2000-01-01"})
    (tmp_path / "legacy.json").write_text(json.dumps({"next_id": 4, "records": records}))
    with TestClient(target.app) as api:
        rows = api.get("/collections/tickets/records", params={"tenant": "ns_a"}, headers=AUTH).json()
    assert sorted(r["data"]["n"] for r in rows) == [0, 1, 2]
    assert (tmp_path / "legacy.uebernommen").exists()


@respx.mock
def test_backend_caps_demo_payloads_and_pages(client, admin_headers):
    demo = settings.demo_target_base_url
    created = respx.post(url__startswith=f"{demo}/collections/").mock(return_value=httpx.Response(201, json={"id": 1}))
    connector = next(c for c in client.get("/connectors", headers=admin_headers).json() if c["type"] == "demo")
    big = {"payload": {"x": "a" * 70_000}}
    assert client.post(f"/connectors/{connector['id']}/test", json=big, headers=admin_headers).status_code == 422
    from backend.app.connectors import DeliveryError, deliver
    from backend.app.db import Connector, get_session

    with get_session() as session:
        row = session.get(Connector, connector["id"])
    import asyncio

    with pytest.raises(DeliveryError):
        asyncio.run(deliver(row, {"x": "a" * 70_000}, "key"))
    assert not created.called

    listing = respx.get(f"{demo}/collections/tickets/records").mock(return_value=httpx.Response(200, json=[]))
    response = client.get("/demo-target/collections/tickets/records", params={"tenant": "demo", "limit": 500},
                          headers=admin_headers)
    assert response.status_code == 422
    client.get("/demo-target/collections/tickets/records", params={"tenant": "demo"}, headers=admin_headers)
    assert listing.calls.last.request.url.params["limit"] == "50"
