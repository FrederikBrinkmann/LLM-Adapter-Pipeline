"""Lokale Modelle über Ollama. Ab Ollama 0.5 wird das JSON-Schema als format übergeben."""
from __future__ import annotations

from typing import Any

import httpx

from ...config import settings
from ..base import LLMError, LLMResult, StructuredRequest
from ..model_config import ModelConfig
from .common import format_http_error, is_retryable_http_error, parse_json_text


def _options(params: dict[str, Any]) -> dict[str, Any]:
    options = {k: params[k] for k in ("temperature", "top_p", "top_k", "num_predict", "seed") if k in params}
    if "max_tokens" in params and "num_predict" not in options:
        options["num_predict"] = params["max_tokens"]
    return options


async def _chat(config: ModelConfig, payload: dict[str, Any]) -> dict[str, Any]:
    url = f"{(config.base_url or settings.ollama_base_url).rstrip('/')}/api/chat"
    async with httpx.AsyncClient(timeout=settings.ollama_timeout_seconds) as client:
        try:
            response = await client.post(url, json=payload)
            response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMError(format_http_error(config.display_name, exc),
                           retryable=is_retryable_http_error(exc)) from exc
    try:
        return response.json()
    except ValueError as exc:
        raise LLMError(f"{config.display_name}: Antwort ist kein JSON") from exc


async def complete_json(config: ModelConfig, request: StructuredRequest) -> LLMResult:
    payload = {
        "model": config.request_model_name,
        "messages": [
            {"role": "system", "content": request.system},
            {"role": "user", "content": request.prompt},
        ],
        "stream": False,
        "format": request.schema,
        "options": _options(config.parameters),
    }
    data = await _chat(config, payload)
    content = (data.get("message") or {}).get("content", "")
    usage = {k: data[k] for k in ("prompt_eval_count", "eval_count") if k in data}
    return LLMResult(parse_json_text(content, provider=config.display_name), config.model_id, usage)


async def complete_text(config: ModelConfig, system: str, prompt: str) -> str:
    payload = {
        "model": config.request_model_name,
        "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
        "stream": False,
        "options": _options(config.parameters),
    }
    data = await _chat(config, payload)
    return (data.get("message") or {}).get("content", "")


__all__ = ["complete_json", "complete_text"]
