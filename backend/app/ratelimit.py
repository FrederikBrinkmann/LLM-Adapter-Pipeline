"""Einfache Anfragebegrenzung im Arbeitsspeicher (gleitendes Fenster von 60 s).

Reicht für eine API-Instanz. Bei mehreren Instanzen begrenzt zusätzlich der vorgeschaltete
Reverse Proxy; für den Produktivbetrieb mit mehreren Instanzen gehört das in Redis o. Ä.
"""
from __future__ import annotations

import hashlib
import threading
import time
from collections import defaultdict, deque

from fastapi import HTTPException, Request, status

_WINDOW = 60.0
_lock = threading.Lock()
_hits: dict[str, deque[float]] = defaultdict(deque)


def _key(bucket: str, ident: str) -> str:
    # IP-Adressen und Benutzerkennungen nur als Hash im Speicher halten
    return bucket + ":" + hashlib.sha256(ident.encode("utf-8")).hexdigest()[:24]


def hit(bucket: str, ident: str, per_minute: int) -> None:
    """Zählt einen Aufruf; wirft 429, wenn das Limit im Fenster überschritten ist."""
    if per_minute <= 0:
        return
    now = time.monotonic()
    key = _key(bucket, ident)
    with _lock:
        queue = _hits[key]
        while queue and queue[0] <= now - _WINDOW:
            queue.popleft()
        if len(queue) >= per_minute:
            raise HTTPException(
                status.HTTP_429_TOO_MANY_REQUESTS,
                {"code": "rate_limited", "message": "Zu viele Anfragen, bitte kurz warten"},
                headers={"Retry-After": "60"},
            )
        queue.append(now)
        if len(_hits) > 50_000:  # Speicher begrenzen
            for stale in [k for k, q in _hits.items() if not q or q[-1] <= now - _WINDOW]:
                _hits.pop(stale, None)


def client_ip(request: Request) -> str:
    return request.client.host if request.client else "unknown"


def reset() -> None:
    with _lock:
        _hits.clear()


__all__ = ["client_ip", "hit", "reset"]
