"""Antworten für die Tests der Postfach- und Antwort-Oberfläche.

frontend/src/test/mail-contract.json entsteht aus der echten API: Demo-Seed, Mock-Modell, nachgebautes
Postfach (tests/fake_mail.py). Ändert sich die Form einer Antwort, schlägt dieser Test fehl. Dann die
Datei neu schreiben und die Typen in frontend/src/api.ts anpassen:

    UPDATE_MAIL_UI_CONTRACT=1 pytest tests/test_mail_ui_contract.py
"""
from __future__ import annotations

import json
import os
import re
from pathlib import Path
from typing import Any

from backend.app.channels import imap as imap_channel, smtp as smtp_channel

from .fake_mail import FakeImap, FakeSmtp, mail
from .test_replies import ingest_from_mailbox, setup_mailbox

CONTRACT = Path(__file__).resolve().parents[1] / "frontend" / "src" / "test" / "mail-contract.json"
FIXED_TIME = "2026-12-20T09:30:00+00:00"
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}")
MESSAGE_ID = re.compile(r"^<[^@>]+@")
# Inhalt frei gestaltbar: nur der Typ zählt
OPAQUE = {"config", "payload", "llm_usage", "fields", "field_confidence", "result", "sync_cursor", "attachments",
          "security", "tls_info"}


def _normalize(value: Any, key: str = "") -> Any:
    """Feste Zeiten und Message-IDs: die Datei bleibt stabil."""
    if isinstance(value, dict):
        return {k: _normalize(v, k) for k, v in value.items()}
    if isinstance(value, list):
        return [_normalize(v, key) for v in value]
    if isinstance(value, str):
        if ISO.match(value):
            return FIXED_TIME
        if key == "message_id" and MESSAGE_ID.match(value) and not value.startswith("<frage-"):
            return MESSAGE_ID.sub("<BEISPIEL@", value)
    return value


def _shape(value: Any, key: str = "") -> Any:
    if key in OPAQUE:
        return "opaque"
    if isinstance(value, dict):
        return {k: _shape(v, k) for k, v in sorted(value.items())}
    if isinstance(value, list):
        return [_shape(value[0], key)] if value else []
    return "scalar"


def _collect(client, headers, monkeypatch) -> dict[str, Any]:
    imap = FakeImap({1: mail(1, sender="kundin@example.org", message_id="<frage-1@example.org>", attachment=True)})
    monkeypatch.setattr(imap_channel, "open_imap", imap)
    monkeypatch.setattr(smtp_channel, "open_smtp", FakeSmtp())
    out: dict[str, Any] = {}

    def call(method: str, path: str, body: Any = None) -> Any:
        response = client.request(method, path, headers=headers, json=body)
        assert response.status_code < 300, (path, response.text)
        return response.json()

    read_only = setup_mailbox(client, headers, "read_only")
    sending = setup_mailbox(client, headers, "send_with_approval")
    job_id = ingest_from_mailbox(sending)

    out["GET /mailboxes"] = call("GET", "/mailboxes")
    out["GET /mailboxes/options"] = call("GET", "/mailboxes/options")
    out["GET /models"] = call("GET", "/models")
    out["GET /usecases"] = call("GET", "/usecases")
    out["POST /mailboxes/{id}/test"] = call("POST", f"/mailboxes/{sending}/test")
    imap.login_error = True
    out["POST /mailboxes/{id}/test (Fehler)"] = call("POST", f"/mailboxes/{read_only}/test")
    imap.login_error = False
    out["GET /jobs/{id}"] = call("GET", f"/jobs/{job_id}")
    out["GET /usecases/{id}"] = call("GET", f"/usecases/{out['GET /jobs/{id}']['use_case_id']}")
    out["GET /jobs/{id}/reply"] = call("GET", f"/jobs/{job_id}/reply")
    draft = call("POST", f"/jobs/{job_id}/reply/draft")
    out["POST /jobs/{id}/reply/draft"] = draft
    body = {"recipient_email": draft["recipient_email"], "subject": draft["subject"], "body": "Danke, erledigt."}
    out["POST /jobs/{id}/reply/save-draft"] = call("POST", f"/jobs/{job_id}/reply/save-draft", body)
    out["POST /jobs/{id}/reply/send"] = call("POST", f"/jobs/{job_id}/reply/send", {**body, "confirm": True})
    return _normalize(out)


def test_mail_ui_contract_matches_api(client, admin_headers, monkeypatch):
    current = _collect(client, admin_headers, monkeypatch)
    if os.environ.get("UPDATE_MAIL_UI_CONTRACT"):
        CONTRACT.write_text(json.dumps(current, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    committed = json.loads(CONTRACT.read_text(encoding="utf-8"))
    assert sorted(committed) == sorted(current), "Endpunkte geändert: UPDATE_MAIL_UI_CONTRACT=1 pytest ..."
    for name in current:
        assert _shape(committed[name]) == _shape(current[name]), (
            f"Antwort von {name} hat eine andere Form als frontend/src/test/mail-contract.json. Neu schreiben mit "
            "UPDATE_MAIL_UI_CONTRACT=1 pytest tests/test_mail_ui_contract.py und die Typen in frontend/src/api.ts prüfen."
        )


def test_mail_ui_contract_has_no_secrets():
    text = CONTRACT.read_text(encoding="utf-8")
    assert "imap-passwort" not in text and "password_encrypted" not in text and "gAAAA" not in text
