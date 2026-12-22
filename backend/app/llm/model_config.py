"""Bekannte Modelle. Aktiviert werden sie über LLM_PIPELINE_LLM_MODEL_IDS.

Provider:
- openai: api.openai.com mit LLM_PIPELINE_OPENAI_API_KEY
- openai_compatible: jede OpenAI-kompatible API (Mistral, IONOS AI Model Hub, Azure OpenAI EU,
  vLLM ...). base_url und der Name der Umgebungsvariable für den Key stehen am Modell.
- ollama: lokal betriebene Modelle
- mock: aufgezeichnete Demo-Antworten, ohne Netz
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal

JsonMode = Literal["json_schema", "json_object"]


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

    @property
    def request_model_name(self) -> str:
        return self.api_model_name or self.model_id


_OPENAI = {"max_completion_tokens": 3000}
_OLLAMA = {"temperature": 0.1, "num_predict": 1500}

MODEL_CONFIGS: tuple[ModelConfig, ...] = (
    ModelConfig("gpt-5.2", "OpenAI GPT-5.2", "openai", dict(_OPENAI)),
    ModelConfig("gpt-5.1", "OpenAI GPT-5.1", "openai", dict(_OPENAI)),
    ModelConfig("gpt-5", "OpenAI GPT-5", "openai", dict(_OPENAI)),
    ModelConfig("gpt-5-mini", "OpenAI GPT-5 mini", "openai", dict(_OPENAI)),
    ModelConfig("gpt-5-nano", "OpenAI GPT-5 nano", "openai", dict(_OPENAI)),
    ModelConfig("o3", "OpenAI o3", "openai", dict(_OPENAI)),
    ModelConfig("o4-mini", "OpenAI o4-mini", "openai", dict(_OPENAI)),
    # Europäische bzw. EU-gehostete Anbieter über OpenAI-kompatible APIs
    ModelConfig(
        "mistral-large",
        "Mistral Large (EU)",
        "openai_compatible",
        {"temperature": 0.0, "max_tokens": 3000},
        base_url="https://api.mistral.ai/v1",
        api_key_env="MISTRAL_API_KEY",
        api_model_name="mistral-large-latest",
    ),
    ModelConfig(
        "mistral-small",
        "Mistral Small (EU)",
        "openai_compatible",
        {"temperature": 0.0, "max_tokens": 3000},
        base_url="https://api.mistral.ai/v1",
        api_key_env="MISTRAL_API_KEY",
        api_model_name="mistral-small-latest",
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
    ),
    # Lokale Modelle (Ollama): für das strikte Schema in zwei Stufen experimentell
    ModelConfig("llama3.1:8b", "LLaMA 3.1 8B (Ollama)", "ollama", dict(_OLLAMA), experimental=True),
    ModelConfig("qwen3:8b", "Qwen 3 8B (Ollama)", "ollama", dict(_OLLAMA), experimental=True),
    ModelConfig("gemma2:9b", "Gemma 2 9B (Ollama)", "ollama", dict(_OLLAMA), experimental=True),
    ModelConfig("mistral:7b", "Mistral 7B (Ollama)", "ollama", dict(_OLLAMA), experimental=True),
    # Aufgezeichnete Antworten für Tests und Offline-Demo
    ModelConfig("mock", "Demo-Aufzeichnung (offline)", "mock"),
)

MODEL_CONFIG_BY_ID: dict[str, ModelConfig] = {config.model_id: config for config in MODEL_CONFIGS}


def get_model_config(model_id: str) -> ModelConfig:
    if model_id not in MODEL_CONFIG_BY_ID:
        raise ValueError(f"Unbekanntes Modell: {model_id}")
    return MODEL_CONFIG_BY_ID[model_id]


def resolve_model_config(model_id: str, overrides: dict[str, Any] | None) -> ModelConfig:
    """Wendet Overrides aus LLM_PIPELINE_LLM_MODEL_OVERRIDES an.

    Unbekannte IDs sind erlaubt, wenn die Overrides mindestens provider (und für
    openai_compatible base_url) angeben. So lassen sich Kundenmodelle ohne Codeänderung anlegen.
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
    }
    return ModelConfig(**fields)


__all__ = [
    "MODEL_CONFIGS",
    "MODEL_CONFIG_BY_ID",
    "ModelConfig",
    "get_model_config",
    "resolve_model_config",
]
