"""Bekannte Modelle. Aktiviert werden sie über LLM_PIPELINE_LLM_MODEL_IDS.

Provider:
- openai: api.openai.com mit LLM_PIPELINE_OPENAI_API_KEY
- openai_compatible: jede OpenAI-kompatible API (Mistral, IONOS AI Model Hub, DeepSeek, Azure OpenAI EU,
  vLLM, llama.cpp-Server ...). base_url und der Name der Umgebungsvariable für den Key stehen am Modell;
  ohne api_key_env wird ohne Key angefragt (lokaler Server).
- ollama: lokal betriebene Modelle
- mock: aufgezeichnete Demo-Antworten, ohne Netz
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

JsonMode = Literal["json_schema", "json_object"]
# Wo das Modell die Daten verarbeitet: local (eigener Server), eu (EU/EWR), us, cn; None = nicht angegeben
DataLocation = Literal["local", "eu", "us", "cn"]
DATA_LOCATIONS: tuple[str, ...] = ("local", "eu", "us", "cn")


@dataclass(frozen=True)
class ModelConfig:
    model_id: str
    display_name: str
    provider: str
    parameters: dict[str, Any] = field(default_factory=dict)
    base_url: str | None = None
    api_key_env: str | None = None
    json_mode: JsonMode = "json_schema"
    api_model_name: str | None = None  # falls die API einen anderen Namen erwartet
    experimental: bool = False
    data_location: DataLocation | None = None
    # Grundlage der Übermittlung in ein Drittland, z. B. "Standardvertragsklauseln" (Anzeige, services/model_access.py)
    transfer_basis: str | None = None

    @property
    def request_model_name(self) -> str:
        return self.api_model_name or self.model_id

    @property
    def third_country(self) -> bool:
        """Verarbeitung außerhalb der EU/des EWR (Drittland)."""
        return self.data_location in ("us", "cn")


_OPENAI = {"max_completion_tokens": 3000}
_OLLAMA = {"temperature": 0.1, "num_predict": 1500}


def _openai(model_id: str, name: str) -> ModelConfig:
    return ModelConfig(model_id, name, "openai", dict(_OPENAI), data_location="us")


def _ollama(model_id: str, name: str) -> ModelConfig:
    return ModelConfig(model_id, name, "ollama", dict(_OLLAMA), experimental=True, data_location="local")


MODEL_CONFIGS: tuple[ModelConfig, ...] = (
    _openai("gpt-5.2", "OpenAI GPT-5.2"),
    _openai("gpt-5.1", "OpenAI GPT-5.1"),
    _openai("gpt-5", "OpenAI GPT-5"),
    _openai("gpt-5-mini", "OpenAI GPT-5 mini"),
    _openai("gpt-5-nano", "OpenAI GPT-5 nano"),
    _openai("o3", "OpenAI o3"),
    _openai("o4-mini", "OpenAI o4-mini"),
    # Europäische bzw. EU-gehostete Anbieter über OpenAI-kompatible APIs
    ModelConfig(
        "mistral-large",
        "Mistral Large (EU)",
        "openai_compatible",
        {"temperature": 0.0, "max_tokens": 3000},
        base_url="https://api.mistral.ai/v1",
        api_key_env="MISTRAL_API_KEY",
        api_model_name="mistral-large-latest",
        data_location="eu",
    ),
    ModelConfig(
        "mistral-small",
        "Mistral Small (EU)",
        "openai_compatible",
        {"temperature": 0.0, "max_tokens": 3000},
        base_url="https://api.mistral.ai/v1",
        api_key_env="MISTRAL_API_KEY",
        api_model_name="mistral-small-latest",
        data_location="eu",
    ),
    ModelConfig(
        "ionos-llama-3.3-70b",
        "Llama 3.3 70B (IONOS AI Model Hub, DE)",
        "openai_compatible",
        {"temperature": 0.0, "max_tokens": 3000},
        base_url="https://openai.inference.de-txl.ionos.com/v1",
        api_key_env="IONOS_AI_TOKEN",
        api_model_name="meta-llama/Llama-3.3-70B-Instruct",
        json_mode="json_object",
        data_location="eu",
    ),
    # Nur für Tests mit erfundenen Daten: Verarbeitung in China (kein Angemessenheitsbeschluss der EU).
    # DeepSeek kennt nur response_format json_object, kein json_schema.
    ModelConfig(
        "deepseek-flash",
        "DeepSeek V4.1 Flash (API, Server in China – nur Testdaten)",
        "openai_compatible",
        {"temperature": 0.0, "max_tokens": 3000},
        base_url="https://api.deepseek.com",
        api_key_env="DEEPSEEK_API_KEY",
        api_model_name="deepseek-flash",
        json_mode="json_object",
        experimental=True,
        data_location="cn",
    ),
    # Lokale Modelle (Ollama): für das strikte Schema in zwei Stufen experimentell
    _ollama("llama3.1:8b", "LLaMA 3.1 8B (Ollama)"),
    _ollama("qwen3:8b", "Qwen 3 8B (Ollama)"),
    _ollama("gemma2:9b", "Gemma 2 9B (Ollama)"),
    _ollama("mistral:7b", "Mistral 7B (Ollama)"),
    # Aufgezeichnete Antworten für Tests und Offline-Demo
    ModelConfig("mock", "Demo-Aufzeichnung (offline)", "mock", data_location="local"),
)

MODEL_CONFIG_BY_ID: dict[str, ModelConfig] = {config.model_id: config for config in MODEL_CONFIGS}


def get_model_config(model_id: str) -> ModelConfig:
    if model_id not in MODEL_CONFIG_BY_ID:
        raise ValueError(f"Unbekanntes Modell: {model_id}")
    return MODEL_CONFIG_BY_ID[model_id]


def resolve_model_config(model_id: str, overrides: dict[str, Any] | None) -> ModelConfig:
    """Wendet Overrides aus LLM_PIPELINE_LLM_MODEL_OVERRIDES an.

    Unbekannte IDs sind erlaubt, wenn die Overrides mindestens provider (und für
    openai_compatible base_url) angeben. So lassen sich Kundenmodelle ohne Codeänderung anlegen,
    etwa ein lokaler llama.cpp-Server:
    {"qwen3-8b": {"provider": "openai_compatible", "base_url": "http://llm:8080/v1",
                  "json_mode": "json_schema", "data_location": "local"}}
    """
    base = MODEL_CONFIG_BY_ID.get(model_id)
    overrides = dict(overrides or {})
    if base is None:
        if "provider" not in overrides:
            raise ValueError(f"Modell '{model_id}' ist unbekannt und hat keinen provider in den Overrides")
        base = ModelConfig(model_id, overrides.get("display_name", model_id), overrides["provider"])
    params = dict(base.parameters)
    params.update(overrides.pop("parameters", {}) or {})
    fields = {
        "model_id": base.model_id,
        "display_name": overrides.get("display_name", base.display_name),
        "provider": overrides.get("provider", base.provider),
        "parameters": params,
        "base_url": overrides.get("base_url", base.base_url),
        "api_key_env": overrides.get("api_key_env", base.api_key_env),
        "json_mode": overrides.get("json_mode", base.json_mode),
        "api_model_name": overrides.get("api_model_name", base.api_model_name),
        "experimental": overrides.get("experimental", base.experimental),
        "data_location": overrides.get("data_location", base.data_location),
        "transfer_basis": overrides.get("transfer_basis", base.transfer_basis),
    }
    if fields["json_mode"] not in ("json_schema", "json_object"):
        raise ValueError(f"Modell '{model_id}': json_mode muss json_schema oder json_object sein")
    if fields["data_location"] is not None and fields["data_location"] not in DATA_LOCATIONS:
        raise ValueError(f"Modell '{model_id}': data_location muss eines von {', '.join(DATA_LOCATIONS)} sein")
    return ModelConfig(**fields)


__all__ = [
    "DATA_LOCATIONS",
    "MODEL_CONFIGS",
    "MODEL_CONFIG_BY_ID",
    "ModelConfig",
    "get_model_config",
    "resolve_model_config",
]
