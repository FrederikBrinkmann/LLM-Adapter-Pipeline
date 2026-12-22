"""Größe und Anzahl von Use-Case-Konfigurationen und Versionen sind begrenzt."""
from __future__ import annotations

import copy

import pytest
from sqlmodel import select

from backend.app.config import settings
from backend.app.db import Job, UseCase, UseCaseVersion, get_session


def _use_case(client, headers):
    uc = next(u for u in client.get("/usecases", headers=headers).json() if u["slug"] == "kundenservice")
    config = client.get(f"/usecases/{uc['id']}", headers=headers).json()["config"]
    return uc, config


def _put(client, headers, uc, config):
    return client.put(f"/usecases/{uc['id']}/config", headers=headers, json={"config": config})


@pytest.mark.parametrize("change", [
    lambda c: c.update(categories=[dict(copy.deepcopy(c["categories"][0]), key=f"k{i}") for i in range(21)],
                       fallback_category=None),
    lambda c: c["categories"][0].update(description="x" * 2_001),
    lambda c: c["categories"][0].update(keywords=["a"] * 31),
    lambda c: c["categories"][0].update(keywords=["a" * 201]),
    lambda c: c.update(prompt_hints="x" * 4_001),
    lambda c: c.update(default_mapping={f"k{i}": "x" * 1_000 for i in range(250)}),  # über 200 kB
], ids=["categories", "description", "keywords", "keyword_length", "prompt_hints", "size"])
def test_new_configs_are_bounded(client, admin_headers, change):
    uc, config = _use_case(client, admin_headers)
    change(config)
    response = _put(client, admin_headers, uc, config)
    assert response.status_code == 422, response.text
    # Auch Prüfen und Probelauf mit ungespeicherter Konfiguration
    assert client.post("/usecases/validate", headers=admin_headers, json={"config": config}).status_code == 422
    dry = client.post(f"/usecases/{uc['id']}/dry-run", headers=admin_headers, json={"text": "Hallo", "config": config})
    assert dry.status_code == 422


def test_free_text_fields_have_max_length(client, admin_headers):
    uc, config = _use_case(client, admin_headers)
    assert client.patch(f"/usecases/{uc['id']}", headers=admin_headers, json={"name": "x" * 121}).status_code == 422
    response = client.put(f"/usecases/{uc['id']}/config", headers=admin_headers,
                          json={"config": config, "note": "x" * 501})
    assert response.status_code == 422
    response = client.post("/usecases", headers=admin_headers,
                           json={"name": "Neu", "description": "x" * 2_001, "config": config})
    assert response.status_code == 422


def test_stored_versions_load_even_if_rules_get_stricter(client, admin_headers):
    uc, config = _use_case(client, admin_headers)
    old = copy.deepcopy(config)
    old["categories"][0]["description"] = "x" * 5_000
    old["default_mapping"] = {"x": "{% if true %}ja{% endif %}"}
    with get_session() as session:
        row = session.exec(select(UseCaseVersion).where(UseCaseVersion.use_case_id == uc["id"])).one()
        row.config = old
        session.add(row)
        session.commit()
    assert client.get(f"/usecases/{uc['id']}", headers=admin_headers).status_code == 200
    assert client.get("/usecases", headers=admin_headers).status_code == 200


def test_config_saves_are_rate_limited(client, admin_headers, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_config_saves_per_minute", 3)
    uc, config = _use_case(client, admin_headers)
    codes = [_put(client, admin_headers, uc, config).status_code for _ in range(4)]
    assert codes == [200, 200, 200, 429]


def test_only_recent_and_used_versions_are_kept(client, admin_headers, monkeypatch):
    monkeypatch.setattr(settings, "max_use_case_versions", 3)
    uc, config = _use_case(client, admin_headers)
    _put(client, admin_headers, uc, config)  # Version 2
    with get_session() as session:
        tenant_id = session.get(UseCase, uc["id"]).tenant_id
        session.add(Job(tenant_id=tenant_id, use_case_id=uc["id"], use_case_version=2, input_text="x",
                        model_id="mock"))
        session.commit()
    for _ in range(4):  # Versionen 3 bis 6
        assert _put(client, admin_headers, uc, config).status_code == 200
    versions = [v["version"] for v in client.get(f"/usecases/{uc['id']}/versions", headers=admin_headers).json()]
    assert versions == [6, 5, 4, 2]
