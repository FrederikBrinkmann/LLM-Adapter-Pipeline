from __future__ import annotations

import json
import logging
from dataclasses import replace
from pathlib import Path

from ..config import settings
from ..privacy.pii import patterns_from_examples
from ..privacy.pseudonymize import Pseudonymizer, should_pseudonymize
from .base import LLMError, LLMResult, StructuredRequest
from .model_config import ModelConfig, get_model_config
from .providers import PROVIDERS, mock

logger = logging.getLogger(__name__)


def supports_provider(provider: str) -> bool:
    return provider in PROVIDERS


class LLMAdapter:
    """Einheitlicher Zugang zu allen Modellen.

    complete_json() liefert ein JSON-Objekt nach Schema. Ist LLM_PIPELINE_LLM_RECORD_DIR gesetzt,
    werden Antworten als Aufnahme für den Mock-Provider gespeichert. Mit
    LLM_PIPELINE_LLM_FALLBACK_TO_MOCK fällt die Demo bei Fehlern auf Aufnahmen zurück.

    Pseudonymisierung: Für externe Modelle (LLM_PIPELINE_PSEUDONYMIZE_MODELS) ersetzt der Adapter
    personenbezogene Angaben in system, prompt und context durch Platzhalter und setzt die Originale
    in der Antwort wieder ein. Die Zuordnung lebt nur während dieses Aufrufs.
    """

    def __init__(self, config: ModelConfig) -> None:
        if not supports_provider(config.provider):
            raise LLMError(f"Provider '{config.provider}' wird nicht unterstützt")
        self.config = config
        self.model_id = config.model_id
        self.display_name = config.display_name
        self.provider = config.provider

    @property
    def pseudonymizes(self) -> bool:
        return should_pseudonymize(self.config.data_location)

    def _pseudonymizer(self, context: dict) -> Pseudonymizer:
        return Pseudonymizer(names=[str(n) for n in context.get("pii_names") or []],
                             id_patterns=patterns_from_examples([str(e) for e in context.get("pii_examples") or []]))

    async def complete_json(self, request: StructuredRequest) -> LLMResult:
        if not self.pseudonymizes:
            return await self._complete_json(request)
        masker = self._pseudonymizer(request.context)
        context = {key: masker.mask(value) if isinstance(value, str) else value
                   for key, value in request.context.items() if key not in ("pii_names", "pii_examples")}
        masked = replace(request, system=masker.mask(request.system), prompt=masker.mask(request.prompt), context=context)
        result = await self._complete_json(masked)
        result.data = masker.unmask(result.data)
        result.usage = {**result.usage, "pseudonymized": masker.replaced}
        return result

    async def _complete_json(self, request: StructuredRequest) -> LLMResult:
        module = PROVIDERS[self.provider]
        try:
            result = await module.complete_json(self.config, request)
        except LLMError as exc:
            if settings.llm_fallback_to_mock and self.provider != "mock":
                logger.warning("LLM-Fehler bei %s, nutze Demo-Aufzeichnung: %s", self.model_id, exc)
                result = await mock.complete_json(get_model_config("mock"), request)
                result.usage = {**result.usage, "fallback_from": self.model_id, "error": str(exc)[:200]}
                return result
            raise
        self._maybe_record(request, result)
        return result

    async def complete_text(self, *, system: str, prompt: str, names: list[str] | None = None) -> str:
        if not self.pseudonymizes:
            return await PROVIDERS[self.provider].complete_text(self.config, system, prompt)
        masker = Pseudonymizer(names=names)
        text = await PROVIDERS[self.provider].complete_text(self.config, masker.mask(system), masker.mask(prompt))
        return masker.unmask(text)

    def _maybe_record(self, request: StructuredRequest, result: LLMResult) -> None:
        record_dir = settings.llm_record_dir
        ctx = request.context
        if not record_dir or result.replayed or self.provider == "mock" or not ctx.get("stage"):
            return
        path = mock.recording_path(ctx["stage"], ctx.get("email_text", ""), ctx.get("category"), Path(record_dir))
        path.parent.mkdir(parents=True, exist_ok=True)
        record = {
            "stage": ctx["stage"],
            "category": ctx.get("category"),
            "model_id": self.model_id,
            "email_preview": (ctx.get("email_text") or "")[:120],
            "response": result.data,
        }
        path.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")


__all__ = ["LLMAdapter", "supports_provider"]
