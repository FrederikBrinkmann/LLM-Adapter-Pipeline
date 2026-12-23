from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class LLMError(RuntimeError):
    """Das Modell konnte die Anfrage nicht erfüllen (Netz, API, ungültiges JSON).

    retryable=False: ein neuer Versuch ändert nichts (Konfiguration fehlt, 4xx außer 408/409/425/429,
    Ablehnung durch das Modell); der Worker gibt dann sofort auf statt mehrfach zu wiederholen.
    """

    def __init__(self, message: str, *, retryable: bool = True) -> None:
        super().__init__(message)
        self.retryable = retryable


@dataclass
class StructuredRequest:
    """Eine Anfrage, die ein JSON-Objekt nach Schema zurückgeben soll."""

    system: str
    prompt: str
    schema: dict[str, Any]
    schema_name: str = "result"
    # Metadaten für Mock und Aufzeichnung: stage, use_case, category, email_text
    context: dict[str, Any] = field(default_factory=dict)


@dataclass
class LLMResult:
    data: dict[str, Any]
    model_id: str
    usage: dict[str, Any] = field(default_factory=dict)
    replayed: bool = False


__all__ = ["LLMError", "LLMResult", "StructuredRequest"]
