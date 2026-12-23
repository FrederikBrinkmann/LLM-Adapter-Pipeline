"""Betriebsereignisse für das Server-Monitoring (Vertrag v1 und v2, siehe MONITORING_EVENTS.md).

Jede Zeile ist ein JSON-Objekt mit festen Schlüsseln. Erlaubt sind nur Zahlen und Werte aus
festen Listen: keine Texte, URLs, Mail-Inhalte, Adressen, Benutzer- oder Mandanten-IDs, Namen
oder Fehlermeldungen. Was nicht exakt einer der Formen entspricht, wird verworfen.

Geschrieben wird nur, wenn LLM_PIPELINE_MONITORING_EVENTS_DIR gesetzt ist, nach
<dir>/<component>/events.log. Bei 5 MiB rotiert die Datei nach events.log.1 (eine Vorgängerdatei).
"""
from __future__ import annotations

import json
import logging
import os
import threading
from pathlib import Path
from typing import Any

try:  # pragma: no cover - fcntl fehlt nur unter Windows
    import fcntl
except ImportError:  # pragma: no cover
    fcntl = None  # type: ignore[assignment]

from .config import settings

logger = logging.getLogger(__name__)

VERSION = 1
# Ereignisse, die erst mit v2 dazugekommen sind; die Formen aus v1 bleiben unverändert v1
EVENT_VERSIONS = {"mail_poll": 2, "mail_out": 2, "guard": 3, "dlp_blocked": 3, "feed_update": 3}
COMPONENTS = frozenset({"api", "worker"})
MAX_BYTES = 5 * 1024 * 1024
MAX_LINE = 256
SLOW_SECONDS = 2.0
HTTP_WINDOW_S = 60

INT = "int"
# Schlüssel in fester Reihenfolge; Werte: INT (nichtnegative Ganzzahl) oder Menge erlaubter Werte
SHAPES: dict[str, tuple[tuple[str, Any], ...]] = {
    "job": (
        ("outcome", frozenset({"delivered", "review", "failed"})),
        ("duration_ms", INT),
        ("provider", frozenset({"mock", "openai", "mistral", "ionos", "ollama"})),
    ),
    "delivery": (
        ("outcome", frozenset({"ok", "failed", "retry"})),
        ("connector", frozenset({"demo", "rest", "webhook"})),
    ),
    "auth": (("outcome", frozenset({"login", "signup", "invite_accepted", "denied", "logout"})),),
    "http": (
        ("window_s", frozenset({HTTP_WINDOW_S})),
        ("requests", INT),
        ("server_errors", INT),
        ("slow", INT),
    ),
    "queue": (("pending", INT), ("oldest_s", INT)),
    "mail_poll": (
        ("outcome", frozenset({"ok", "failed"})),
        ("protocol", frozenset({"imap", "pop3"})),
        ("imported", INT),
    ),
    "mail_out": (
        ("action", frozenset({"draft", "send"})),
        ("outcome", frozenset({"ok", "failed"})),
    ),
    # v3: Sicherheitsprüfungen (ein Ereignis je auslösendem Signal und Vorgang)
    "guard": (
        ("signal", frozenset({"injection_suspected", "spam", "spam_suspect", "sender_caution", "high_risk",
                              "check_failed"})),
    ),
    "dlp_blocked": (("action", frozenset({"draft", "send", "followup"})),),
    "feed_update": (
        ("feed", frozenset({"phishing", "malware", "adult", "disposable"})),
        ("outcome", frozenset({"ok", "failed"})),
        ("entries", INT),
    ),
}

_lock = threading.Lock()


def _valid(value: Any, rule: Any) -> bool:
    if rule == INT:
        return isinstance(value, int) and not isinstance(value, bool) and 0 <= value < 10**12
    return isinstance(value, (str, int)) and not isinstance(value, bool) and value in rule


def build_line(event: str, fields: dict[str, Any]) -> str | None:
    """Liefert die JSON-Zeile oder None, wenn die Angaben nicht exakt dem Vertrag entsprechen."""
    shape = SHAPES.get(event)
    if shape is None or set(fields) != {key for key, _ in shape}:
        return None
    if not all(_valid(fields[key], rule) for key, rule in shape):
        return None
    record: dict[str, Any] = {"v": EVENT_VERSIONS.get(event, VERSION), "event": event}
    record.update((key, fields[key]) for key, _ in shape)
    line = json.dumps(record, separators=(",", ":"), ensure_ascii=True)
    return line if len(line.encode("ascii")) <= MAX_LINE else None


def provider_label(provider: str, base_url: str | None = None) -> str:
    """Ordnet einen Modell-Anbieter einem Wert der festen Liste zu."""
    if provider in ("mock", "openai", "ollama"):
        return provider
    url = (base_url or "").lower()
    if "mistral" in url:
        return "mistral"
    if "ionos" in url:
        return "ionos"
    return "openai"  # sonstige OpenAI-kompatible Endpunkte


def emit(component: str, event: str, **fields: Any) -> bool:
    directory = settings.monitoring_events_dir
    if not directory or component not in COMPONENTS:
        return False
    line = build_line(event, fields)
    if line is None:
        logger.warning("Monitoring-Ereignis verworfen (passt nicht zum Vertrag): %s", event if event in SHAPES else "?")
        return False
    data = (line + "\n").encode("ascii")
    folder = Path(directory) / component
    path = folder / "events.log"
    try:
        with _lock:
            folder.mkdir(parents=True, exist_ok=True, mode=0o750)
            # Mehrere Worker-Prozesse teilen sich die Datei: Rotation unter Dateisperre
            with open(folder / ".lock", "a") as lock_file:
                if fcntl:
                    fcntl.flock(lock_file, fcntl.LOCK_EX)
                try:
                    if path.exists() and path.stat().st_size + len(data) > MAX_BYTES:
                        os.replace(path, folder / "events.log.1")
                    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o640)
                    try:
                        os.write(fd, data)
                    finally:
                        os.close(fd)
                finally:
                    if fcntl:
                        fcntl.flock(lock_file, fcntl.LOCK_UN)
    except OSError as exc:
        logger.warning("Monitoring-Ereignis nicht geschrieben: %s", exc.__class__.__name__)
        return False
    return True


class HttpStats:
    """Zählt Anfragen der API und schreibt einmal pro Minute ein http-Ereignis."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self.requests = 0
        self.server_errors = 0
        self.slow = 0

    def record(self, status_code: int, seconds: float) -> None:
        with self._lock:
            self.requests += 1
            if status_code >= 500:
                self.server_errors += 1
            if seconds > SLOW_SECONDS:
                self.slow += 1

    def flush(self) -> bool:
        with self._lock:
            requests, errors, slow = self.requests, self.server_errors, self.slow
            self.requests = self.server_errors = self.slow = 0
        if requests == 0:
            return False
        return emit("api", "http", window_s=HTTP_WINDOW_S, requests=requests, server_errors=errors, slow=slow)


http_stats = HttpStats()


__all__ = ["EVENT_VERSIONS", "HttpStats", "SHAPES", "build_line", "emit", "http_stats", "provider_label"]
