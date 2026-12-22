"""Abgeschotteter Render-Prozess für Kunden-Mappings.

Warum ein eigener Prozess: Eine Vorlage ist Code des Kunden. Auch mit Sandbox und Grenzen in
mapping.py soll kein Ausdruck die API oder den Worker blockieren oder ihren Speicher füllen können.
Einen Thread kann man nicht abbrechen, einen Prozess schon.

Aufbau (bewusst einfach):
- API und Worker halten je einen kleinen Vorrat langlebiger Kindprozesse
  (``python -m backend.app.usecases.render_worker``, höchstens LLM_PIPELINE_MAPPING_WORKERS).
- Anfrage und Antwort sind je eine JSON-Zeile über stdin/stdout (kein pickle).
- Das Kind bekommt keine Umgebungsvariablen außer Suchpfad und Sprache, also keine Schlüssel oder
  Passwörter, und lädt die Einstellungen der App nicht.
- Das Kind setzt sich selbst RLIMIT_AS (Speicher, LLM_PIPELINE_MAPPING_MEMORY_MB über dem Stand nach
  dem Start) und vor jeder Anfrage RLIMIT_CPU (LLM_PIPELINE_MAPPING_TIMEOUT_SECONDS + 1 s).
- Die Eltern warten höchstens LLM_PIPELINE_MAPPING_TIMEOUT_SECONDS. Danach wird das Kind getötet und
  beim nächsten Bedarf neu gestartet; der Aufrufer bekommt einen MappingError.
"""
from __future__ import annotations

import atexit
import json
import os
import queue
import select
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

from .mapping import MappingError

ROOT_DIR = Path(__file__).resolve().parents[3]
MAX_RESPONSE_BYTES = 2_000_000
TIMEOUT_MESSAGE = "Mapping abgebrochen: Zeitlimit überschritten"
CRASH_MESSAGE = "Mapping abgebrochen: Speicher- oder Zeitlimit überschritten"
BUSY_MESSAGE = "Mapping gerade ausgelastet, bitte gleich erneut versuchen"


def _settings() -> tuple[float, int, int]:
    from ..config import settings

    return (max(float(settings.mapping_timeout_seconds), 0.1), max(int(settings.mapping_memory_mb), 32),
            max(int(settings.mapping_workers), 1))


class _Child:
    def __init__(self, timeout: float, memory_mb: int) -> None:
        env = {
            "PYTHONPATH": os.pathsep.join([str(ROOT_DIR), *(p for p in sys.path if p and os.path.isdir(p))]),
            "PATH": os.environ.get("PATH", "/usr/bin:/bin"),
            "LANG": "C.UTF-8",
            "PYTHONIOENCODING": "utf-8",
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        self.proc = subprocess.Popen(
            [sys.executable, "-B", "-m", "backend.app.usecases.render_worker", str(timeout), str(memory_mb)],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=None, cwd=str(ROOT_DIR), env=env,
            close_fds=True,
        )
        os.set_blocking(self.proc.stdin.fileno(), False)
        os.set_blocking(self.proc.stdout.fileno(), False)
        self.fresh = True

    def alive(self) -> bool:
        return self.proc.poll() is None

    def kill(self) -> None:
        try:
            self.proc.kill()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=2)
        except subprocess.TimeoutExpired:
            pass
        for stream in (self.proc.stdin, self.proc.stdout):
            try:
                stream.close()
            except OSError:
                pass

    def request(self, data: bytes, deadline: float) -> dict[str, Any]:
        out_fd, in_fd = self.proc.stdout.fileno(), self.proc.stdin.fileno()
        view = memoryview(data)
        while view:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            _, writable, _ = select.select([], [in_fd], [], remaining)
            if not writable:
                continue
            try:
                written = os.write(in_fd, view)
            except BlockingIOError:
                continue
            view = view[written:]
        buffer = bytearray()
        while not buffer.endswith(b"\n"):
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise TimeoutError
            readable, _, _ = select.select([out_fd], [], [], remaining)
            if not readable:
                continue
            try:
                chunk = os.read(out_fd, 65536)
            except BlockingIOError:
                continue
            if not chunk:
                raise EOFError
            buffer += chunk
            if len(buffer) > MAX_RESPONSE_BYTES:
                raise EOFError
        return json.loads(buffer)


class _Pool:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.idle: queue.LifoQueue[_Child] = queue.LifoQueue()
        self.started = 0

    def _acquire(self, timeout: float, memory_mb: int, size: int, wait: float) -> _Child:
        try:
            return self.idle.get_nowait()
        except queue.Empty:
            pass
        with self.lock:
            if self.started < size:
                self.started += 1
                try:
                    return _Child(timeout, memory_mb)
                except Exception:
                    self.started -= 1
                    raise
        try:
            return self.idle.get(timeout=wait)
        except queue.Empty:
            raise MappingError(BUSY_MESSAGE) from None

    def _discard(self, child: _Child) -> None:
        child.kill()
        with self.lock:
            self.started -= 1

    def render(self, template: Any, context: dict[str, Any]) -> Any:
        timeout, memory_mb, size = _settings()
        try:
            data = (json.dumps({"template": template, "context": context}, ensure_ascii=False, default=str)
                    + "\n").encode("utf-8")
        except (TypeError, ValueError) as exc:
            raise MappingError("Kontext lässt sich nicht als JSON darstellen") from exc
        child = self._acquire(timeout, memory_mb, size, wait=timeout * 2 + 5)
        if not child.alive():
            self._discard(child)
            child = self._acquire(timeout, memory_mb, size, wait=timeout * 2 + 5)
        # Start des Kindes (Import) zählt nicht zum Zeitlimit der Vorlage
        deadline = time.monotonic() + timeout + (5.0 if child.fresh else 0.0)
        child.fresh = False
        try:
            answer = child.request(data, deadline)
        except TimeoutError:
            self._discard(child)
            raise MappingError(TIMEOUT_MESSAGE) from None
        except (EOFError, OSError, ValueError):
            self._discard(child)
            raise MappingError(CRASH_MESSAGE) from None
        if answer.get("restart"):
            self._discard(child)
        else:
            self.idle.put(child)
        if not answer.get("ok"):
            raise MappingError(str(answer.get("error") or CRASH_MESSAGE)[:500])
        return answer.get("result")

    def shutdown(self) -> None:
        while True:
            try:
                child = self.idle.get_nowait()
            except queue.Empty:
                break
            child.kill()
        with self.lock:
            self.started = 0


_pool = _Pool()
atexit.register(_pool.shutdown)


def render_isolated(template: Any, context: dict[str, Any]) -> Any:
    return _pool.render(template, context)


def shutdown() -> None:
    _pool.shutdown()


# Kindprozess -----------------------------------------------------------------------------
def _limit_memory(memory_mb: int) -> None:
    try:
        import resource

        with open("/proc/self/statm", encoding="ascii") as handle:
            current = int(handle.read().split()[0]) * os.sysconf("SC_PAGE_SIZE")
        limit = current + memory_mb * 1024 * 1024
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    except (ImportError, OSError, ValueError):
        pass  # nicht Linux: dann gilt nur das Zeitlimit der Eltern


def _limit_cpu(seconds: float) -> None:
    try:
        import resource

        used = sum(os.times()[:2])
        _, hard = resource.getrlimit(resource.RLIMIT_CPU)
        soft = int(used + seconds) + 1
        if hard != resource.RLIM_INFINITY:
            soft = min(soft, hard)
        resource.setrlimit(resource.RLIMIT_CPU, (soft, hard))
    except (ImportError, OSError, ValueError):
        pass


def _child_main(timeout: float, memory_mb: int) -> None:
    from .mapping import render_mapping_local

    _limit_memory(memory_mb)
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    for line in stdin:
        _limit_cpu(timeout)
        restart = False
        try:
            request = json.loads(line)
            result = render_mapping_local(request["template"], request["context"])
            answer = {"ok": True, "result": result}
            encoded = json.dumps(answer, ensure_ascii=False, default=str)
        except MappingError as exc:
            encoded = json.dumps({"ok": False, "error": str(exc)}, ensure_ascii=False)
        except MemoryError:
            encoded = json.dumps({"ok": False, "error": CRASH_MESSAGE, "restart": True}, ensure_ascii=False)
            restart = True
        except RecursionError:
            encoded = json.dumps({"ok": False, "error": "Mapping zu tief verschachtelt", "restart": True})
            restart = True
        except Exception as exc:  # noqa: BLE001 - jede Vorlage endet mit einer Antwort
            encoded = json.dumps({"ok": False, "error": f"Mapping fehlgeschlagen ({exc.__class__.__name__})"})
        stdout.write(encoded.encode("utf-8") + b"\n")
        stdout.flush()
        if restart:
            return


if __name__ == "__main__":
    _child_main(float(sys.argv[1]), int(sys.argv[2]))
