"""Monitoring-Ereignisse (Vertrag v1 bis v3): jede geschriebene Zeile muss einer erlaubten Form entsprechen."""
from __future__ import annotations

import json
import re
from pathlib import Path

import httpx
import pytest
import respx

from backend.app import monitoring
from backend.app.config import settings
from backend.app.demo.samples import SAMPLES

from .conftest import PASSWORD
from .oidc_helpers import CSRF, FakeIdP, configure, login

ALLOWED = {
    "job": {"outcome": {"delivered", "review", "failed"}, "duration_ms": int,
            "provider": {"mock", "openai", "mistral", "ionos", "ollama"}},
    "delivery": {"outcome": {"ok", "failed", "retry"}, "connector": {"demo", "rest", "webhook"}},
    "auth": {"outcome": {"login", "signup", "invite_accepted", "denied", "logout"}},
    "http": {"window_s": {60}, "requests": int, "server_errors": int, "slow": int},
    "queue": {"pending": int, "oldest_s": int},
    # v3: Sicherheitsschichten (nur Codes)
    "guard": {"signal": {"injection_suspected", "spam", "spam_suspect", "sender_caution", "high_risk",
                         "check_failed"}},
    "dlp_blocked": {"action": {"draft", "send", "followup"}},
}
ORDER = {
    "job": ["v", "event", "outcome", "duration_ms", "provider"],
    "delivery": ["v", "event", "outcome", "connector"],
    "auth": ["v", "event", "outcome"],
    "http": ["v", "event", "window_s", "requests", "server_errors", "slow"],
    "queue": ["v", "event", "pending", "oldest_s"],
    "guard": ["v", "event", "signal"],
    "dlp_blocked": ["v", "event", "action"],
}
COMPONENT = {"job": {"worker"}, "delivery": {"worker"}, "queue": {"worker"}, "auth": {"api"}, "http": {"api"},
             "guard": {"api", "worker"}, "dlp_blocked": {"api"}}


def check_line(line: str, component: str) -> dict:
    assert len(line.encode()) <= 256
    assert re.fullmatch(r'\{[a-z_":,0-9]*\}', line), line  # nur Kleinbuchstaben, Ziffern, Struktur
    record = json.loads(line)
    event = record["event"]
    assert record["v"] == monitoring.EVENT_VERSIONS.get(event, 1)
    assert list(record) == ORDER[event], line
    assert component in COMPONENT[event]
    for key, rule in ALLOWED[event].items():
        value = record[key]
        if rule is int:
            assert isinstance(value, int) and not isinstance(value, bool) and value >= 0
        else:
            assert value in rule, line
    return record


def read_events(directory: Path) -> list[tuple[str, dict]]:
    out = []
    for component in ("api", "worker"):
        for name in ("events.log.1", "events.log"):
            path = directory / component / name
            if path.exists():
                for line in path.read_text().splitlines():
                    out.append((component, check_line(line, component)))
    return out


@pytest.fixture
def events_dir(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "monitoring_events_dir", str(tmp_path))
    return tmp_path


def test_build_line_rejects_everything_outside_the_contract():
    assert monitoring.build_line("auth", {"outcome": "login"}) == '{"v":1,"event":"auth","outcome":"login"}'
    assert monitoring.build_line("auth", {"outcome": "kunde@example.org"}) is None
    assert monitoring.build_line("auth", {"outcome": "login", "user": 1}) is None
    assert monitoring.build_line("job", {"outcome": "review", "duration_ms": -1, "provider": "mock"}) is None
    assert monitoring.build_line("job", {"outcome": "review", "duration_ms": True, "provider": "mock"}) is None
    assert monitoring.build_line("job", {"outcome": "review", "duration_ms": 1.5, "provider": "mock"}) is None
    assert monitoring.build_line("http", {"window_s": 30, "requests": 1, "server_errors": 0, "slow": 0}) is None
    assert monitoring.build_line("error", {"message": "x"}) is None
    assert monitoring.provider_label("openai_compatible", "https://api.mistral.ai/v1") == "mistral"
    assert monitoring.provider_label("openai_compatible", "https://openai.inference.de-txl.ionos.com/v1") == "ionos"


def test_nothing_is_written_without_directory(tmp_path):
    assert settings.monitoring_events_dir in (None, "")
    assert monitoring.emit("api", "auth", outcome="login") is False
    assert list(tmp_path.iterdir()) == []


def test_rotation_keeps_one_previous_file(events_dir, monkeypatch):
    monkeypatch.setattr(monitoring, "MAX_BYTES", 200)
    for _ in range(30):
        assert monitoring.emit("api", "auth", outcome="login")
    files = sorted(p.name for p in (events_dir / "api").iterdir() if not p.name.startswith("."))
    assert files == ["events.log", "events.log.1"]
    assert (events_dir / "api" / "events.log").stat().st_size <= 200
    read_events(events_dir)


@respx.mock
def test_all_emitted_lines_match_the_contract(client, seeded, events_dir, monkeypatch):
    from worker.run_worker import emit_queue

    from .test_api import run_worker_until_idle

    # Passwort-Anmeldung (lokal) und Fehlversuch
    client.post("/auth/login", json={"email": "demo@inbound.local", "password": "falsch"})
    token = client.post("/auth/login", json={"email": "demo@inbound.local", "password": PASSWORD}).json()["access_token"]
    headers = {"Authorization": f"Bearer {token}"}

    # Vorgänge: zugestellt, Prüfung, Zustellung mit Wiederholung
    responses = iter([httpx.Response(503), httpx.Response(201, json={"id": 1})] + [httpx.Response(201, json={"id": 2})] * 10)
    respx.post(url__regex=r"http://demo-target\.test/collections/.*/records").mock(side_effect=lambda r: next(responses))
    for sample in (SAMPLES["kundenservice"][0], SAMPLES["versicherung-schaden"][2]):
        slug = "kundenservice" if sample in SAMPLES["kundenservice"] else "versicherung-schaden"
        client.post("/ingest", headers=headers, json={"use_case": slug, "text": sample["text"],
                                                      "sender_email": sample["sender_email"],
                                                      "sender_name": sample["sender_name"]})
    emit_queue()
    run_worker_until_idle()
    emit_queue()

    # Abmelden, HTTP-Statistik
    client.post("/auth/logout", headers=CSRF)
    monitoring.http_stats.flush()

    # OIDC: Neuanmeldung, abgelehnt, Einladung angenommen
    configure(monkeypatch)
    idp = FakeIdP(claims={"email_verified": True})
    idp.install(respx.mock)
    login(client, idp)
    client.post("/auth/accept-terms", json={"version": settings.terms_version}, headers=CSRF)
    client.get("/auth/oidc/kunden/callback", params={"error": "access_denied"}, follow_redirects=False)
    from backend.app.db import Role, Tenant, get_session
    from backend.app.routes.members import create_invite

    with get_session() as session:
        _, link = create_invite(session, session.get(Tenant, seeded.tenant_id), "kunde@example.org", Role.REVIEWER, None)
    assert client.post("/invites/accept", json={"token": link.rsplit("#", 1)[1]}, headers=CSRF).status_code == 200

    events = read_events(events_dir)
    seen = {(c, e["event"], e.get("outcome")) for c, e in events}
    for expected in [("api", "auth", "login"), ("api", "auth", "denied"), ("api", "auth", "logout"),
                     ("api", "auth", "signup"), ("api", "auth", "invite_accepted"), ("api", "http", None), ("worker", "queue", None),
                     ("worker", "job", "delivered"), ("worker", "job", "review"),
                     ("worker", "delivery", "ok"), ("worker", "delivery", "retry")]:
        assert expected in seen, expected
    queue = [e for c, e in events if e["event"] == "queue"]
    assert queue[0]["pending"] == 2 and queue[-1]["pending"] == 0
    # Keine E-Mail-Adressen, Namen oder Texte irgendwo in den Dateien
    blob = "".join(p.read_text() for p in events_dir.rglob("events.log*"))
    for forbidden in ("@", "Demo GmbH", "Kim", "https", "kunde", "Paket"):
        assert forbidden not in blob
