"""Mock-Provider: spielt aufgezeichnete Antworten ab, ohne Netz.

Aufnahmen liegen als JSON in backend/app/demo/recordings/. Der Schlüssel besteht aus
Stufe (classify oder extract), Kategorie (bei extract) und einem Hash des Mailtexts.
Gibt es keine Aufnahme, antwortet der Provider mit einer einfachen Heuristik und niedriger
Sicherheit, sodass der Vorgang in der Prüfung landet statt abzubrechen. Für Antwortentwürfe
(Stufe reply) liefert er einen neutralen Text mit Platzhaltern.
"""
from __future__ import annotations

import hashlib
import json
import re
from functools import lru_cache
from pathlib import Path
from typing import Any

from ..base import LLMResult, StructuredRequest
from ..model_config import ModelConfig

RECORDINGS_DIR = Path(__file__).resolve().parents[2] / "demo" / "recordings"


def normalize_text(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "")).strip().lower()


def recording_key(stage: str, email_text: str, category: str | None = None) -> str:
    digest = hashlib.sha256(normalize_text(email_text).encode("utf-8")).hexdigest()[:16]
    return f"{stage}-{category}-{digest}" if stage == "extract" else f"{stage}-{digest}"


def recording_path(stage: str, email_text: str, category: str | None = None, base: Path | None = None) -> Path:
    return (base or RECORDINGS_DIR) / f"{recording_key(stage, email_text, category)}.json"


@lru_cache(maxsize=1)
def _load_all() -> dict[str, dict[str, Any]]:
    from ...demo.samples import sample_recordings

    result: dict[str, dict[str, Any]] = dict(sample_recordings())
    if RECORDINGS_DIR.exists():
        for path in RECORDINGS_DIR.glob("*.json"):
            try:
                payload = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError):
                continue
            result[path.stem] = payload.get("response", payload)
    return result


def reload_recordings() -> None:
    _load_all.cache_clear()


def find_recording(request: StructuredRequest) -> dict[str, Any] | None:
    ctx = request.context
    if not ctx.get("stage") or ctx.get("email_text") is None:
        return None
    key = recording_key(ctx["stage"], ctx["email_text"], ctx.get("category"))
    return _load_all().get(key)


# Alle Muster laufen über bis zu 100 kB fremden Text: begrenzte Wiederholungen und ein Lookbehind,
# damit kein Muster in langen Zeichenfolgen ohne Treffer quadratisch oft neu ansetzt.
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
_PHONE = re.compile(r"(?<![\d+])\+?\d[\d /-]{6,30}\d")
_DATE = re.compile(r"\b(\d{1,2})\.(\d{1,2})\.(\d{4})\b")


def _heuristic_classify(request: StructuredRequest) -> dict[str, Any]:
    text = normalize_text(request.context.get("email_text", ""))
    categories: list[dict[str, Any]] = request.context.get("categories") or []
    best_key, best_score = None, -1
    for cat in categories:
        words = " ".join(
            [cat.get("key", ""), cat.get("label", ""), cat.get("description", ""), " ".join(cat.get("keywords", []))]
        ).lower()
        tokens = {w for w in re.findall(r"[a-zäöüß]{4,}", words)}
        score = sum(1 for token in tokens if token in text)
        if score > best_score:
            best_key, best_score = cat.get("key"), score
    return {
        "category": best_key or (categories[0]["key"] if categories else "other"),
        "confidence": "low",
        "reason": "Offline-Heuristik ohne Sprachmodell",
    }


def _heuristic_extract(request: StructuredRequest) -> dict[str, Any]:
    text = request.context.get("email_text", "")
    fields_meta: list[dict[str, Any]] = request.context.get("fields") or []
    out: dict[str, Any] = {}
    for meta in fields_meta:
        name, ftype = meta["name"], meta.get("type", "string")
        value, evidence = None, None
        if ftype == "list":
            value = []
        elif "mail" in name and (m := _EMAIL.search(text)):
            value, evidence = m.group(0), m.group(0)
        elif ("phone" in name or "telefon" in name) and (m := _PHONE.search(text)):
            value, evidence = m.group(0).strip(), m.group(0).strip()
        elif ftype == "date" and (m := _DATE.search(text)):
            value, evidence = f"{m.group(3)}-{int(m.group(2)):02d}-{int(m.group(1)):02d}", m.group(0)
        out[name] = {"value": value, "evidence": evidence, "confidence": "low"}
    first_line = next((line.strip() for line in text.splitlines() if line.strip()), "Eingegangene Mail")
    return {"summary": first_line[:120], "fields": out}


def _heuristic_reply(request: StructuredRequest) -> dict[str, Any]:
    name = request.context.get("sender_name")
    greeting = f"Guten Tag {name}," if name else "Guten Tag,"
    body = (
        f"{greeting}\n\nvielen Dank für Ihre Nachricht. Wir haben Ihr Anliegen erhalten und kümmern uns darum. "
        "Bis [Datum einsetzen] erhalten Sie eine ausführliche Antwort.\n\nFreundliche Grüße\n"
        + (request.context.get("signature") or "")
    )
    return {"body": body.strip()}


async def complete_json(config: ModelConfig, request: StructuredRequest) -> LLMResult:
    recorded = find_recording(request)
    if recorded is not None:
        return LLMResult(recorded, config.model_id, replayed=True)
    stage = request.context.get("stage")
    if stage == "reply":
        return LLMResult(_heuristic_reply(request), config.model_id, usage={"heuristic": True})
    data = _heuristic_classify(request) if stage == "classify" else _heuristic_extract(request)
    return LLMResult(data, config.model_id, usage={"heuristic": True})


async def complete_text(config: ModelConfig, system: str, prompt: str) -> str:
    return ""


__all__ = [
    "RECORDINGS_DIR",
    "complete_json",
    "complete_text",
    "find_recording",
    "normalize_text",
    "recording_key",
    "recording_path",
    "reload_recordings",
]
