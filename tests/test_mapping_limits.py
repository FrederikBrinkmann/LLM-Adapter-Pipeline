"""Kunden-Mappings dürfen API und Worker weder blockieren noch ihren Speicher füllen."""
from __future__ import annotations

import time

import pytest

from backend.app.config import settings
from backend.app.usecases import render_worker
from backend.app.usecases.mapping import MappingError, check_template, render_mapping

CONTEXT = {"summary": "Titel", "category": "complaint", "fields": {"amount": 12.5},
           "email": {"text": "ab " * 33_000}}


@pytest.fixture
def fresh_pool():
    render_worker.shutdown()
    yield
    render_worker.shutdown()


@pytest.mark.parametrize("template", [
    "{{ 7 ** 10**9 }}",
    "{{ 7 ** 7 ** 7 }}",
    "x{{ (fields|length + 7) ** 900000 }}",
    "{{ 'a' * 400000000 }}",
    "{{ [1, 2, 3] * 10**8 }}",
    "{{ '%999999999d' % 1 }}",
    "{{ 'a'.center(999999999) }}",
    "{{ email.text|replace('a', email.text) }}",
    "{{ [email.text, email.text]|join(email.text) }}",
    "{{ lipsum(100000) }}",
    "{{ range(100000)|list }}",
    "{{ ('{0.__class__}'|attr('format'))(1) }}",
    {"a": "{{ email.text }}", "b": "{{ email.text }}", "c": "{{ email.text }}"},
])
def test_expensive_templates_fail_fast(template):
    started = time.monotonic()
    with pytest.raises(MappingError):
        render_mapping(template, CONTEXT)
    # Zeitlimit plus Neustart des Render-Prozesses; großzügig, damit volle Testläufe nicht wackeln
    assert time.monotonic() - started < float(settings.mapping_timeout_seconds) + 8


@pytest.mark.parametrize("template", [
    "{% for a in range(100000) %}{% for b in range(300) %}{% endfor %}{% endfor %}x",
    "{% set x = 1 %}{{ x }}",
    "a {# Kommentar #} b",
    "{{ email.text|center(10) }}",
    "{{ email.text|format(1) }}",
])
def test_only_expressions_and_safe_filters(template):
    with pytest.raises(MappingError):
        check_template({"x": template})


def test_regular_templates_still_work():
    template = {
        "title": "Neu: {{ summary|upper }} ({{ fields.amount * 2 }})",
        "queue": "{{ {'complaint': 'Reklamation'}.get(category, 'Support') }}",
        "words": "{{ email.text.split()|length }}",
        "tags": ["inbound", "{{ category }}"],
        "none": "{{ fields.unknown }}",
    }
    check_template(template)
    assert render_mapping(template, CONTEXT) == {
        "title": "Neu: TITEL (25.0)", "queue": "Reklamation", "words": 33_000,
        "tags": ["inbound", "complaint"], "none": None,
    }


def test_render_process_has_hard_time_limit(monkeypatch, fresh_pool):
    monkeypatch.setattr(settings, "mapping_timeout_seconds", 0.5)
    # Jeder Schritt ist für sich erlaubt, zusammen dauert es viele Sekunden
    slow = {f"k{i}": "{{ email.text.split(' ')" + "|map('upper')" * 60 + "|list|length }}" for i in range(40)}
    started = time.monotonic()
    with pytest.raises(MappingError, match="abgebrochen"):
        render_mapping(slow, CONTEXT)
    assert time.monotonic() - started < 8
    # Der nächste Aufruf bekommt einen frischen Prozess
    assert render_mapping("{{ email.text|length }}", CONTEXT) == 99_000


def test_render_process_has_memory_limit(monkeypatch, fresh_pool):
    monkeypatch.setattr(settings, "mapping_memory_mb", 40)
    big = "{{ (" + "~".join(["email.text"] * 700) + ")|length }}"
    with pytest.raises(MappingError):
        render_mapping(big, CONTEXT)
    assert render_mapping("{{ summary }}", CONTEXT) == "Titel"


def test_saving_a_statement_template_is_rejected(client, admin_headers):
    uc = client.get("/usecases", headers=admin_headers).json()[0]
    config = client.get(f"/usecases/{uc['id']}", headers=admin_headers).json()["config"]
    config["default_mapping"] = {"x": "{% for a in range(10) %}{% endfor %}"}
    response = client.put(f"/usecases/{uc['id']}/config", json={"config": config}, headers=admin_headers)
    assert response.status_code == 422
    assert "Anweisungen" in response.text


def test_render_mapping_endpoint_limits_and_errors(client, admin_headers, monkeypatch):
    body = {"mapping": {"x": "{{ 7 ** 10**9 }}"}, "context": {}}
    response = client.post("/usecases/render-mapping", json=body, headers=admin_headers)
    assert response.status_code == 200 and response.json()["ok"] is False

    from backend.app.routes import usecases as routes

    def boom(*_args, **_kwargs):
        raise RuntimeError("intern /etc/passwd")

    monkeypatch.setattr(routes, "render_mapping", boom)
    response = client.post("/usecases/render-mapping", json=body, headers=admin_headers)
    assert response.status_code == 400
    assert "passwd" not in response.text

    monkeypatch.setattr(settings, "rate_limit_render_mapping_per_minute", 3)
    codes = [client.post("/usecases/render-mapping", json=body, headers=admin_headers).status_code
             for _ in range(4)]
    assert codes[-1] == 429
