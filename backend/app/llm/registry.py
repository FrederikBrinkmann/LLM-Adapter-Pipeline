from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .adapter import LLMAdapter

REGISTERED_MODELS: dict[str, "LLMAdapter"] = {}


def register_model(model: "LLMAdapter") -> None:
    REGISTERED_MODELS[model.model_id] = model


def get_model(model_id: str) -> "LLMAdapter":
    if not REGISTERED_MODELS:
        from .setup import initialize_models

        initialize_models()
    try:
        return REGISTERED_MODELS[model_id]
    except KeyError as exc:
        raise KeyError(f"Unbekanntes Modell '{model_id}'") from exc


def list_models() -> list["LLMAdapter"]:
    return list(REGISTERED_MODELS.values())


def clear_registry() -> None:
    REGISTERED_MODELS.clear()


__all__ = ["clear_registry", "get_model", "list_models", "register_model"]
