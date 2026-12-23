from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


class DeliveryError(RuntimeError):
    def __init__(self, message: str, *, retryable: bool, status_code: int | None = None, body: Any = None,
                 retry_after: float | None = None):
        super().__init__(message)
        self.retryable = retryable
        self.status_code = status_code
        self.body = body
        # Sekunden aus dem Header Retry-After (429, 503): frühester nächster Versuch
        self.retry_after = retry_after


@dataclass
class DeliveryResult:
    status_code: int
    body: dict[str, Any] = field(default_factory=dict)
    reference: str | None = None


def reference_from(body: Any, path: str | None = None) -> str | None:
    """Liest die ID des angelegten Datensatzes aus der Antwort, z. B. path='data.id'."""
    if not isinstance(body, dict):
        return None
    if path:
        current: Any = body
        for part in path.split("."):
            if not isinstance(current, dict):
                return None
            current = current.get(part)
        return str(current) if current not in (None, "") else None
    for key in ("id", "ticket_id", "reference", "key", "number"):
        if body.get(key) not in (None, ""):
            return str(body[key])
    return None


__all__ = ["DeliveryError", "DeliveryResult", "reference_from"]
