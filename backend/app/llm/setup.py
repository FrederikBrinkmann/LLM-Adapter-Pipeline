from __future__ import annotations

import logging

from ..config import settings
from .adapter import LLMAdapter
from .model_config import resolve_model_config
from .registry import clear_registry, register_model

logger = logging.getLogger(__name__)


def initialize_models() -> None:
    clear_registry()
    ids = list(dict.fromkeys(settings.llm_model_ids))
    if "mock" not in ids:
        ids.append("mock")  # immer verfügbar, damit Demo und Tests ohne Netz laufen
    for model_id in ids:
        config = resolve_model_config(model_id, settings.llm_model_overrides.get(model_id))
        register_model(LLMAdapter(config))
    if settings.llm_default_model not in ids:
        raise ValueError(f"Standardmodell '{settings.llm_default_model}' ist nicht in LLM_PIPELINE_LLM_MODEL_IDS")
