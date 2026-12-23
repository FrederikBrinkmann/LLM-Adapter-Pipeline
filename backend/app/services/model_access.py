"""Welche Sprachmodelle ein Mandant nutzen darf (Ort der Verarbeitung, DSGVO).

- Lokale Modelle (eigener Server) sind immer erlaubt.
- Externe Modell-APIs (EU wie Drittland) nur nach Freigabe je Modell durch einen Admin des Mandanten.
  Die Freigabe ist die dokumentierte Weisung des Mandanten: wer, wann, welches Modell, welcher
  Hinweistext bestätigt wurde (tenants.settings.model_opt_ins, Protokoll "tenant.model_opt_in").
- Modelle in China (kein Angemessenheitsbeschluss) dürfen nach Freigabe nur für Test- und Beispieldaten
  genutzt werden und nie Standardmodell eines Anwendungsfalls oder Postfachs sein. Pseudonymisierung
  ändert daran nichts.
- Berufsgeheimnisträger (§ 203 StGB, Einstellung professional_secrecy): nur lokale Modelle, keine Freigabe möglich.

Ohne Freigabe antwortet die API mit 403, der Worker beendet den Vorgang ohne Wiederholung. Das gilt auch
für Mandanten, die es vor dieser Regel schon gab: es gibt keine stillschweigende Freigabe.
"""
from __future__ import annotations

from typing import TYPE_CHECKING, Any

from ..db import utcnow
from ..llm.registry import get_model

if TYPE_CHECKING:
    from ..db import Tenant
    from ..llm.adapter import LLMAdapter
    from ..llm.model_config import ModelConfig

CHINA_TEXT = ("Nur für Test- und Beispieldaten. Keine echten personenbezogenen Daten: Übermittlung nach China "
              "ohne Angemessenheitsbeschluss, kein wirksamer Schutz möglich.")
EXTERNAL_TEXT = ("Mails dieses Mandanten werden zur Auswertung an {provider} übermittelt ({where}). Ich bestätige "
                 "als Admin, dass dafür eine Rechtsgrundlage und ein Vertrag zur Auftragsverarbeitung bestehen. "
                 "Pseudonymisierte Daten bleiben personenbezogene Daten; die Pseudonymisierung ersetzt beides nicht.")


class ModelNotAllowed(ValueError):
    """Modell ist für diesen Mandanten nicht freigegeben."""


def _settings(tenant: "Tenant | None") -> dict[str, Any]:
    return (tenant.settings or {}) if tenant is not None else {}


def is_local(config: "ModelConfig") -> bool:
    return config.data_location == "local"


def professional_secrecy(tenant: "Tenant | None") -> bool:
    return _settings(tenant).get("professional_secrecy") is True


def location_note(config: "ModelConfig") -> str:
    """Ort und Übermittlungsgrundlage für die Anzeige."""
    loc = config.data_location
    if loc == "local":
        return "eigener Server"
    if loc == "eu":
        return "EU/EWR"
    if loc == "cn":
        return "China, kein Angemessenheitsbeschluss: nur Test- und Beispieldaten"
    if loc == "us":
        basis = config.transfer_basis or ("Standardvertragsklauseln" if "anthropic" in (config.base_url or "") else None)
        return f"USA, {basis}" if basis else "USA: Übermittlungsgrundlage prüfen (Angemessenheitsbeschluss oder Standardvertragsklauseln)"
    return "Ort nicht angegeben"


def opt_in_text(config: "ModelConfig") -> str:
    if config.data_location == "cn":
        return CHINA_TEXT
    provider = config.display_name
    return EXTERNAL_TEXT.format(provider=provider, where=location_note(config))


def opted_in(tenant: "Tenant | None", config: "ModelConfig") -> bool:
    return config.model_id in (_settings(tenant).get("model_opt_ins") or {})


def allowed(tenant: "Tenant | None", model: "LLMAdapter") -> bool:
    if is_local(model.config):
        return True
    if professional_secrecy(tenant):
        return False
    return opted_in(tenant, model.config)


def reason(tenant: "Tenant | None", model: "LLMAdapter") -> str:
    if professional_secrecy(tenant):
        return (f"Modell '{model.model_id}' läuft nicht auf einem eigenen Server. Dieser Mandant ist als "
                "Berufsgeheimnisträger eingestellt: nur lokale Modelle.")
    return (f"Modell '{model.model_id}' ({location_note(model.config)}) ist für diesen Mandanten nicht freigegeben. "
            "Ein Admin kann es unter Einstellungen → Ort der Verarbeitung freigeben.")


def require(tenant: "Tenant | None", model_id: str) -> "LLMAdapter":
    """Modell holen und prüfen. KeyError bei unbekanntem Modell, ModelNotAllowed ohne Freigabe."""
    model = get_model(model_id)
    if not allowed(tenant, model):
        raise ModelNotAllowed(reason(tenant, model))
    return model


def require_default(tenant: "Tenant | None", model_id: str) -> "LLMAdapter":
    """Wie require, aber für Standardmodelle (Anwendungsfall, Postfach): China nie."""
    model = require(tenant, model_id)
    if model.config.data_location == "cn":
        raise ModelNotAllowed(f"Modell '{model.model_id}' verarbeitet in China und darf nie Standardmodell sein. "
                              + CHINA_TEXT)
    return model


def record_opt_in(tenant: "Tenant", config: "ModelConfig", user_id: int | None) -> dict[str, Any]:
    entry = {"by_user_id": user_id, "at": utcnow().isoformat(), "location": config.data_location,
             "text": opt_in_text(config)}
    data = dict(tenant.settings or {})
    data["model_opt_ins"] = {**(data.get("model_opt_ins") or {}), config.model_id: entry}
    tenant.settings = data
    return entry


def withdraw_opt_in(tenant: "Tenant", model_id: str) -> bool:
    data = dict(tenant.settings or {})
    opt_ins = dict(data.get("model_opt_ins") or {})
    found = opt_ins.pop(model_id, None) is not None
    data["model_opt_ins"] = opt_ins
    tenant.settings = data
    return found


def describe(tenant: "Tenant | None", model: "LLMAdapter") -> dict[str, Any]:
    """Angaben für GET /models: Ort, Freigabe, Hinweistext."""
    config = model.config
    return {
        "allowed": allowed(tenant, model),
        "external": not is_local(config),
        "location_note": location_note(config),
        "opt_in_text": None if is_local(config) else opt_in_text(config),
        "test_data_only": config.data_location == "cn",
    }


__all__ = [
    "CHINA_TEXT", "ModelNotAllowed", "allowed", "describe", "location_note", "opt_in_text", "professional_secrecy",
    "record_opt_in", "require", "require_default", "withdraw_opt_in",
]
