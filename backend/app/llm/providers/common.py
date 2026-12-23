from __future__ import annotations

import json
import re
from typing import Any

import httpx

from ..base import LLMError


_ERROR_CODE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")


def _error_type(response: httpx.Response) -> str | None:
    """Nur die Fehlerart aus der Antwort (z. B. invalid_request_error), nie den Text: der kann Mail-Inhalt enthalten."""
    try:
        data = response.json()
    except ValueError:
        return None
    error = data.get("error") if isinstance(data, dict) else None
    if isinstance(error, dict):
        for key in ("type", "code"):
            value = error.get(key)
            if isinstance(value, str) and _ERROR_CODE.match(value):
                return value
    return None


def format_http_error(provider: str, exc: httpx.HTTPError) -> str:
    """Fehlermeldung für Vorgang und Log: Status und Fehlerart, kein Antworttext des Anbieters."""
    if isinstance(exc, httpx.HTTPStatusError):
        kind = _error_type(exc.response)
        return f"{provider}: HTTP {exc.response.status_code}" + (f" ({kind})" if kind else "")
    return f"{provider}: {exc.__class__.__name__}"


def is_retryable_http_error(exc: BaseException) -> bool:
    if isinstance(exc, httpx.HTTPStatusError):
        return exc.response.status_code in {408, 409, 425, 429} or exc.response.status_code >= 500
    return isinstance(exc, httpx.TransportError)


def parse_json_text(text: str, *, provider: str) -> dict[str, Any]:
    """Liest ein JSON-Objekt aus Modelltext, auch wenn es in ```json``` steht."""

    def _try(payload: str) -> dict[str, Any] | None:
        try:
            value = json.loads(payload)
        except json.JSONDecodeError:
            return None
        return value if isinstance(value, dict) else None

    content = (text or "").strip()
    if not content:
        raise LLMError(f"{provider}: leere Antwort")
    parsed = _try(content)
    if parsed is not None:
        return parsed
    fenced = re.match(r"^```(?:json)?\s*(.*)```$", content, flags=re.DOTALL)
    if fenced and (parsed := _try(fenced.group(1).strip())) is not None:
        return parsed
    start, end = content.find("{"), content.rfind("}")
    if start != -1 and end > start and (parsed := _try(content[start : end + 1])) is not None:
        return parsed
    raise LLMError(f"{provider}: Antwort ist kein gültiges JSON")


__all__ = ["format_http_error", "is_retryable_http_error", "parse_json_text"]
