"""Modell-Voreinstellungen: DeepSeek (json_object), lokale OpenAI-kompatible Server, Datenort."""
from __future__ import annotations

import json

import httpx
import pytest
import respx

from backend.app.config import settings
from backend.app.llm.base import LLMError, StructuredRequest
from backend.app.llm.model_config import get_model_config, resolve_model_config
from backend.app.llm.providers import openai as openai_provider
from backend.app.llm.setup import initialize_models

SCHEMA = {"type": "object", "properties": {"body": {"type": "string"}}, "required": ["body"]}


def _request() -> StructuredRequest:
    return StructuredRequest(system="Du schreibst E-Mails.", prompt="Bitte antworten.", schema=SCHEMA,
                             schema_name="reply")


def _answer(content: str) -> httpx.Response:
    return httpx.Response(200, json={"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 3}})


def test_deepseek_preset_is_marked_as_china_and_uses_json_object():
    config = get_model_config("deepseek-flash")
    assert config.provider == "openai_compatible" and config.json_mode == "json_object"
    assert config.api_key_env == "DEEPSEEK_API_KEY" and config.base_url == "https://api.deepseek.com"
    assert config.data_location == "cn" and config.third_country
    assert "China" in config.display_name and "Testdaten" in config.display_name
    assert get_model_config("mistral-large").third_country is False
    assert get_model_config("gpt-5.2").third_country is True


@respx.mock
async def test_json_object_mode_puts_schema_and_word_json_into_the_prompt(monkeypatch):
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-key")
    route = respx.post("https://api.deepseek.com/chat/completions").mock(return_value=_answer('{"body": "Hallo"}'))
    result = await openai_provider.complete_json(get_model_config("deepseek-flash"), _request())
    assert result.data == {"body": "Hallo"}
    sent = json.loads(route.calls.last.request.content)
    assert sent["response_format"] == {"type": "json_object"}
    assert sent["model"] == "deepseek-flash" and sent["max_tokens"] == 3000
    system = sent["messages"][0]["content"]
    assert "json" in system and '"required":["body"]' in system
    assert route.calls.last.request.headers["Authorization"] == "Bearer test-key"


@respx.mock
async def test_local_llama_cpp_override_without_key_uses_json_schema():
    config = resolve_model_config("qwen3-8b", {"provider": "openai_compatible", "base_url": "http://llm.local:8080/v1",
                                                "json_mode": "json_schema", "data_location": "local"})
    route = respx.post("http://llm.local:8080/v1/chat/completions").mock(return_value=_answer('{"body": "ok"}'))
    result = await openai_provider.complete_json(config, _request())
    assert result.data == {"body": "ok"}
    sent = json.loads(route.calls.last.request.content)
    assert sent["response_format"]["type"] == "json_schema"
    assert sent["messages"][0]["content"] == "Du schreibst E-Mails."
    assert "Authorization" not in route.calls.last.request.headers
    assert config.third_country is False


async def test_missing_key_is_reported_without_request(monkeypatch):
    monkeypatch.delenv("DEEPSEEK_API_KEY", raising=False)
    with pytest.raises(LLMError, match="DEEPSEEK_API_KEY"):
        await openai_provider.complete_json(get_model_config("deepseek-flash"), _request())


def test_override_rejects_unknown_json_mode_and_location():
    with pytest.raises(ValueError):
        resolve_model_config("x", {"provider": "openai_compatible", "base_url": "http://a", "json_mode": "xml"})
    with pytest.raises(ValueError):
        resolve_model_config("x", {"provider": "openai_compatible", "base_url": "http://a", "data_location": "mars"})


def test_models_endpoint_shows_data_location(client, admin_headers, monkeypatch):
    monkeypatch.setattr(settings, "llm_model_ids", ["mock", "deepseek-flash", "qwen3-8b"])
    monkeypatch.setattr(settings, "llm_model_overrides", {"qwen3-8b": {
        "provider": "openai_compatible", "base_url": "http://llm.local:8080/v1", "display_name": "Qwen3 8B (lokal)",
        "data_location": "local"}})
    initialize_models()
    models = {m["model_id"]: m for m in client.get("/models", headers=admin_headers).json()}
    assert models["deepseek-flash"]["data_location"] == "cn" and models["deepseek-flash"]["third_country"] is True
    assert models["qwen3-8b"]["data_location"] == "local" and models["qwen3-8b"]["third_country"] is False
    assert models["mock"]["third_country"] is False
