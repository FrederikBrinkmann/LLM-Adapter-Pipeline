"""OpenAI und OpenAI-kompatible APIs (Mistral, IONOS AI Model Hub, DeepSeek, Azure OpenAI, vLLM, llama.cpp)."""
from __future__ import annotations

import json
import os
from typing import Any

import httpx

from ...config import settings
from ..base import LLMError, LLMResult, StructuredRequest
from ..model_config import ModelConfig
from .common import format_http_error, is_retryable_http_error, parse_json_text

_PASSTHROUGH = ("temperature", "top_p", "frequency_penalty", "presence_penalty", "stop", "seed")


def _endpoint_and_key(config: ModelConfig) -> tuple[str, str | None]:
    if config.provider == "openai":
        base, key = settings.openai_api_base, settings.openai_api_key
        name = "LLM_PIPELINE_OPENAI_API_KEY"
    else:
        base = config.base_url or ""
        if not base:
            raise LLMError(f"Modell '{config.model_id}': base_url fehlt", retryable=False)
        name = config.api_key_env or ""
        if not name:
            # Ohne api_key_env: lokaler Server (llama.cpp, vLLM) ohne Anmeldung
            return f"{base.rstrip('/')}/chat/completions", None
        key = os.environ.get(name)
    if not key:
        raise LLMError(f"Modell '{config.model_id}': API-Key fehlt ({name})", retryable=False)
    return f"{base.rstrip('/')}/chat/completions", key


def _token_limit(config: ModelConfig, params: dict[str, Any]) -> dict[str, Any]:
    limit = params.get("max_completion_tokens") or params.get("max_output_tokens") or params.get("max_tokens")
    if limit is None:
        return {}
    # OpenAI nutzt max_completion_tokens, die meisten kompatiblen APIs max_tokens
    key = "max_completion_tokens" if config.provider == "openai" else "max_tokens"
    return {key: limit}


async def _post(config: ModelConfig, payload: dict[str, Any]) -> dict[str, Any]:
    url, key = _endpoint_and_key(config)
    headers = {"Content-Type": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    async with httpx.AsyncClient(timeout=settings.openai_timeout_seconds) as client:
        try:
            response = await client.post(url, headers=headers, json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(format_http_error(config.display_name, exc),
                           retryable=is_retryable_http_error(exc)) from exc
    try:
        return response.json()
    except ValueError as exc:
        raise LLMError(f"{config.display_name}: Antwort ist kein JSON") from exc


def _message_text(data: dict[str, Any], provider: str) -> str:
    try:
        message = data["choices"][0]["message"]
    except (KeyError, IndexError, TypeError) as exc:
        raise LLMError(f"{provider}: Antwort ohne message") from exc
    if message.get("refusal"):
        raise LLMError(f"{provider}: Modell hat abgelehnt", retryable=False)  # Begründung nicht speichern
    content = message.get("content")
    if isinstance(content, list):
        content = "".join(part.get("text", "") for part in content if isinstance(part, dict))
    if not isinstance(content, str):
        raise LLMError(f"{provider}: unerwartetes Antwortformat")
    return content


def schema_instruction(request: StructuredRequest) -> str:
    """Für json_object: Das Modell sieht das Schema sonst nicht. DeepSeek verlangt außerdem das Wort
    „json“ im Prompt, sonst lehnt die API die Anfrage ab."""
    schema = json.dumps(request.schema, ensure_ascii=False, separators=(",", ":"))
    return (
        "\n\nAntworte nur mit einem einzigen json-Objekt ohne weiteren Text. "
        f"Es muss diesem JSON-Schema entsprechen:\n{schema}"
    )


async def complete_json(config: ModelConfig, request: StructuredRequest) -> LLMResult:
    params = config.parameters
    system = request.system
    if config.json_mode == "json_object":
        system += schema_instruction(request)
    payload: dict[str, Any] = {
        "model": config.request_model_name,
        "messages": [
            {"role": "system", "content": system},
            {"role": "user", "content": request.prompt},
        ],
    }
    if config.json_mode == "json_schema":
        payload["response_format"] = {
            "type": "json_schema",
            "json_schema": {"name": request.schema_name, "schema": request.schema, "strict": True},
        }
    else:
        payload["response_format"] = {"type": "json_object"}
    payload.update({k: params[k] for k in _PASSTHROUGH if params.get(k) is not None})
    payload.update(_token_limit(config, params))

    data = await _post(config, payload)
    content = _message_text(data, config.display_name)
    return LLMResult(
        data=parse_json_text(content, provider=config.display_name),
        model_id=config.model_id,
        usage=data.get("usage") or {},
    )


async def complete_text(config: ModelConfig, system: str, prompt: str) -> str:
    payload: dict[str, Any] = {
        "model": config.request_model_name,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
    }
    payload.update(_token_limit(config, config.parameters))
    data = await _post(config, payload)
    return _message_text(data, config.display_name)


__all__ = ["complete_json", "complete_text", "schema_instruction"]
