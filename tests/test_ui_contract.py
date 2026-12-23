"""Vertrag zwischen API und Oberfläche.

Die Tests der Oberfläche (frontend/src/test) arbeiten mit Antworten, die dieses Modul aus der echten API
erzeugt: Demo-Seed, Mock-Modell, ein paar Vorgänge. Ändert sich die Form einer Antwort (Felder kommen
hinzu oder fallen weg), schlägt dieser Test fehl. Dann die Datei neu schreiben und die Typen in
frontend/src/api.ts anpassen:

    UPDATE_UI_CONTRACT=1 pytest tests/test_ui_contract.py
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

import httpx
import respx

from backend.app.demo.samples import SAMPLES

from .conftest import login
from .test_api import _created_record, _ingest, run_worker_until_idle

CONTRACT = Path(__file__).resolve().parents[1] / "frontend" / "src" / "test" / "contract.json"
DEMO = "http://demo-target.test"
FIXED_TIME = "2026-12-20T09:30:00+00:00"
# Platzhalter statt echter Schlüssel und Einladungstoken
SAMPLE_KEY = "ilab_BEISPIEL_nur_fuer_tests_0000000000"
SAMPLE_LINK = "http://testserver/einladung#BEISPIEL-TOKEN"
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
# Inhalt frei gestaltbar (Konfiguration, Zähler je Status, Felder je Kategorie): nur der Typ zählt
OPAQUE = {"config", "settings", "details", "by_status", "by_category", "fields", "payload", "request_payload",
          "llm_usage", "usage", "field_confidence", "mapping", "default_mapping", "categories_config", "security",
          "tls_info"}


def _normalize(value: Any, key: str = "") -> Any:
    """Feste Zeiten und Idempotenzschlüssel: die Datei bleibt stabil."""
    if isinstance(value, dict):
        return {k: _normalize(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize(v, key) for v in value]
    if isinstance(value, str):
        if key == "idempotency_key":
            return "ilab-BEISPIEL"
        if ISO.match(value):
            return FIXED_TIME
    return value


def _shape(value: Any, key: str = "") -> Any:
    if key in OPAQUE:
        return "opaque"
    if isinstance(value, dict):
        return {k: _shape(v, k) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [_shape(value[0], key)] if value else []
    return "scalar"


@respx.mock
def _collect(client) -> dict[str, Any]:
    respx.post(url__regex=rf"{DEMO}/collections/.+/records").mock(side_effect=_created_record)
    respx.delete(f"{DEMO}/records").mock(return_value=httpx.Response(200, json={"deleted": 3}))

    admin = {**login(client, "demo@inbound.local"), "X-Tenant": "demo"}
    superadmin = {**login(client, "admin@inbound.local"), "X-Tenant": "demo"}
    out: dict[str, Any] = {}

    def get(path: str, headers=admin, **params) -> Any:
        response = client.get(path, headers=headers, params=params)
        assert response.status_code == 200, (path, response.text)
        return response.json()

    def send(method: str, path: str, body: Any = None, headers=admin) -> Any:
        response = client.request(method, path, headers=headers, json=body)
        assert response.status_code < 300, (path, response.text)
        return response.json()

    # Vorgänge: zugestellt, zur Prüfung (dann korrigiert), abgelehnt
    delivered = _ingest(client, admin, "versicherung-schaden", SAMPLES["versicherung-schaden"][0])
    review = _ingest(client, admin, "versicherung-schaden", SAMPLES["versicherung-schaden"][2])
    rejected = _ingest(client, admin, "kundenservice", SAMPLES["kundenservice"][4])
    run_worker_until_idle()
    out["GET /review"] = get("/review")
    send("PATCH", f"/review/{review}", {"fields": {"policy_number": "VS-555001"}})
    send("POST", f"/review/{rejected}/reject", {"reason": "Spam"})

    out["GET /auth/config"] = get("/auth/config")
    out["GET /auth/me (admin)"] = get("/auth/me")
    out["GET /auth/me (superadmin)"] = get("/auth/me", headers=superadmin)
    out["GET /health"] = get("/health")
    out["GET /models"] = get("/models")

    use_cases = get("/usecases")
    out["GET /usecases"] = use_cases
    uc_id = next(u["id"] for u in use_cases if u["slug"] == "versicherung-schaden")
    detail = get(f"/usecases/{uc_id}")
    config = detail["config"]
    config["prompt_hints"] = (config.get("prompt_hints") or "") + "\nSchadennummern beginnen mit S-."
    send("PUT", f"/usecases/{uc_id}/config", {"config": config, "note": "Hinweis zu Schadennummern"})
    out["GET /usecases/{id}"] = get(f"/usecases/{uc_id}")
    out["GET /usecases/{id}/versions"] = get(f"/usecases/{uc_id}/versions")
    out["GET /usecases/{id}/versions/{version}"] = get(f"/usecases/{uc_id}/versions/1")
    out["GET /usecases/{id}/stats"] = get(f"/usecases/{uc_id}/stats")
    out["GET /usecases/{id}/samples"] = get(f"/usecases/{uc_id}/samples")[:2]
    sample = SAMPLES["versicherung-schaden"][0]
    out["POST /usecases/{id}/dry-run"] = send("POST", f"/usecases/{uc_id}/dry-run", {
        "text": sample["text"], "subject": sample["subject"], "sender_email": sample["sender_email"]})

    out["GET /jobs"] = get("/jobs")
    out["GET /jobs/overview"] = get("/jobs/overview")
    out["GET /jobs/{id}"] = get(f"/jobs/{delivered}")
    send("POST", "/connectors/from-template", {
        "template": "zammad", "name": "Zammad Support",
        "values": {"base_url": "https://support.example.org", "group": "Service"},
        "secrets": {"api_key": "zammad-beispiel-token"}})
    out["GET /connectors"] = get("/connectors")
    out["GET /connectors/templates"] = get("/connectors/templates")

    out["GET /mailboxes/options"] = get("/mailboxes/options")
    send("POST", "/mailboxes", {"name": "Posteingang", "protocol": "imap", "host": "imap.example.org", "port": 993,
                                "tls_mode": "ssl", "username": "eingang@example.org", "password": "geheim-123",
                                "use_case_id": uc_id})
    out["GET /mailboxes"] = get("/mailboxes")

    out["POST /api-keys"] = {**send("POST", "/api-keys", {"name": "Mailserver"}), "key": SAMPLE_KEY}
    revoked = send("POST", "/api-keys", {"name": "Altes System"})
    send("DELETE", f"/api-keys/{revoked['id']}")
    out["GET /api-keys"] = get("/api-keys")

    out["GET /members"] = get("/members")
    out["POST /invites"] = {**send("POST", "/invites", {"email": "pruefer@example.org", "role": "reviewer"}),
                            "link": SAMPLE_LINK}
    out["GET /invites"] = get("/invites")
    out["GET /tenant/limits"] = get("/tenant/limits")
    out["DELETE /demo-target/records"] = send("DELETE", "/demo-target/records?tenant=demo")
    out["GET /audit"] = get("/audit", limit=20)
    out["GET /account"] = get("/account")
    out["GET /tenants"] = get("/tenants", headers=superadmin)
    data = _normalize(out)
    # Präfixe der API-Keys sind zufällig: fest, aber je Key verschieden (die Oberfläche zeigt sie nebeneinander)
    for item in [data["POST /api-keys"], *data["GET /api-keys"]]:
        item["prefix"] = f"ilab_BSPL{item['id']:02d}"
    for entry in data["GET /audit"]["items"] if isinstance(data["GET /audit"], dict) else data["GET /audit"]:
        if isinstance(entry.get("details"), dict) and "prefix" in entry["details"]:
            entry["details"]["prefix"] = f"ilab_BSPL{int(entry['target_id']):02d}"
    return data


def test_ui_contract_matches_api(client, seeded):
    current = _collect(client)
    if os.environ.get("UPDATE_UI_CONTRACT"):
        CONTRACT.write_text(json.dumps(current, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    committed = json.loads(CONTRACT.read_text(encoding="utf-8"))
    assert sorted(committed) == sorted(current), "Endpunkte im Vertrag geändert: UPDATE_UI_CONTRACT=1 pytest ..."
    for name in current:
        assert _shape(committed[name]) == _shape(current[name]), (
            f"Antwort von {name} hat eine andere Form als frontend/src/test/contract.json. "
            "Neu schreiben mit UPDATE_UI_CONTRACT=1 pytest tests/test_ui_contract.py und die Typen in "
            "frontend/src/api.ts prüfen."
        )


def test_ui_contract_has_no_secrets():
    text = CONTRACT.read_text(encoding="utf-8")
    assert "ilab_BEISPIEL" in text
    assert not re.search(r"ilab_(?!BEISPIEL)[A-Za-z0-9_-]{20,}", text)
    assert not re.search(r"einladung#(?!BEISPIEL)", text)
