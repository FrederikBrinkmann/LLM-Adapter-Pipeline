"""Harness: schickt jeden Datensatz durch den Produktionspfad und speichert die Vorhersagen.

    python -m evaluation.benchmark.cli run --split dev --model mock
    EVAL_OPENAI_BASE_URL=http://127.0.0.1:8080/v1 EVAL_OPENAI_MODEL=qwen3-8b \
        python -m evaluation.benchmark.cli run --split dev --model qwen3-8b-local --sample 300

Produktionspfad = backend.app.pipeline.analyze.analyze() mit dem Eval-Profil (profile.py): gleiche Prompts,
gleiche JSON-Schemas, gleicher Adapter, gleiche Prüfung (evaluate). Das Backend wird nur gelesen.

Anhänge: analyze() kennt keine Anhänge. Bis es eine Schnittstelle gibt, hängt die Harness den Anhangtext
an den Mailtext an ("--- Anhang: rechnung ---").

Pseudonymisierung (--mask regex|ner|combo|gold): Mailtext und Betreff werden vor dem LLM maskiert, die
Platzhalter in der Rohantwort vor der Prüfung (evaluate) wieder ersetzt. analyze() hat dafür keinen
Haken, deshalb ruft die Harness die öffentlichen Stufen classify/extract/evaluate einzeln auf.
"""
from __future__ import annotations

import asyncio
import json
import os
import random
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path
from typing import Any, Iterable

from .schema import read_jsonl

ATTACHMENT_SEPARATOR = "\n\n--- Anhang: {name} ---\n"
DEFAULT_TIMEOUT = 900.0


def compose_text(rec: dict[str, Any]) -> str:
    text = rec["input_text"]
    if rec.get("attachment_text"):
        name = "rechnung.pdf" if rec.get("modality") == "pdf_text" else "rechnung.xml"
        text += ATTACHMENT_SEPARATOR.format(name=name) + rec["attachment_text"]
    return text


def stratified_sample(records: list[dict[str, Any]], n: int | None, seed: int = 20261223,
                      keep_adversarial: bool = True) -> list[dict[str, Any]]:
    """Proportionale Stichprobe je Quelle x Anwendungsfall x Sprache x Schwierigkeit (mind. 1 je Schicht)."""
    if not n or n >= len(records):
        return list(records)
    adversarial = [r for r in records if r["difficulty"] == "adversarial"] if keep_adversarial else []
    rest = [r for r in records if r not in adversarial] if keep_adversarial else list(records)
    strata: dict[tuple, list[dict[str, Any]]] = defaultdict(list)
    for r in rest:
        strata[(r["source"], r["use_case"], r["language"], r["difficulty"])].append(r)
    rng = random.Random(seed)
    budget = max(n - len(adversarial), len(strata))
    out = []
    for key in sorted(strata):
        group = sorted(strata[key], key=lambda r: r["id"])
        rng.shuffle(group)
        k = max(1, round(budget * len(group) / len(rest)))
        out.extend(group[:k])
    return sorted(out + adversarial, key=lambda r: r["id"])


# --- Modelle ----------------------------------------------------------------------------------------
def setup_models(model_ids: list[str]) -> None:
    """Modelle im Backend registrieren. Unbekannte IDs mit EVAL_OPENAI_BASE_URL -> OpenAI-kompatibler Endpunkt."""
    from backend.app.config import settings
    from backend.app.llm.model_config import MODEL_CONFIG_BY_ID
    from backend.app.llm.setup import initialize_models

    settings.llm_fallback_to_mock = False  # Fehler sollen als Fehler zählen, nicht als Demo-Antwort
    settings.llm_record_dir = None
    settings.openai_timeout_seconds = float(os.environ.get("EVAL_TIMEOUT_SECONDS", DEFAULT_TIMEOUT))
    settings.ollama_timeout_seconds = settings.openai_timeout_seconds
    overrides = dict(settings.llm_model_overrides)
    for mid in model_ids:
        if mid in MODEL_CONFIG_BY_ID or mid in overrides:
            continue
        base_url = os.environ.get("EVAL_OPENAI_BASE_URL")
        if not base_url:
            raise SystemExit(f"Modell '{mid}' unbekannt: EVAL_OPENAI_BASE_URL setzen (OpenAI-kompatibler Endpunkt)")
        key_env = os.environ.get("EVAL_OPENAI_API_KEY_ENV", "EVAL_OPENAI_API_KEY")
        os.environ.setdefault(key_env, "lokal-ohne-schluessel")  # llama.cpp/vLLM lokal brauchen keinen Schlüssel
        overrides[mid] = {
            "provider": "openai_compatible", "base_url": base_url, "api_key_env": key_env,
            "api_model_name": os.environ.get("EVAL_OPENAI_MODEL", mid),
            "json_mode": os.environ.get("EVAL_JSON_MODE", "json_schema"),
            "parameters": {"temperature": float(os.environ.get("EVAL_TEMPERATURE", "0")),
                           "max_tokens": int(os.environ.get("EVAL_MAX_TOKENS", "3000")),
                           **({"seed": int(os.environ["EVAL_SEED"])} if os.environ.get("EVAL_SEED") else {})},
            "display_name": f"{mid} (OpenAI-kompatibel)",
        }
    settings.llm_model_overrides = overrides
    settings.llm_model_ids = list(dict.fromkeys([*settings.llm_model_ids, *model_ids]))
    if settings.llm_default_model not in settings.llm_model_ids:
        settings.llm_default_model = model_ids[0]
    initialize_models()


# --- Vorhersage -------------------------------------------------------------------------------------
def _usage_tokens(usage: dict[str, Any]) -> dict[str, int]:
    prompt = completion = 0
    for stage in ("classify", "extract"):
        u = usage.get(stage) or {}
        prompt += int(u.get("prompt_tokens") or u.get("prompt_eval_count") or 0)
        completion += int(u.get("completion_tokens") or u.get("eval_count") or 0)
    return {"prompt_tokens": prompt, "completion_tokens": completion}


def _analysis_to_prediction(analysis: Any) -> dict[str, Any]:
    return {
        "category": analysis.category,
        "classification_confidence": analysis.classification_confidence,
        "values": analysis.values(),
        "field_confidence": {k: v.confidence for k, v in analysis.fields.items()},
        "invalid_fields": analysis.invalid_fields,
        "summary": analysis.summary,
        "confidence": analysis.confidence,
        "priority": analysis.priority,
        "review_reasons": analysis.review_reasons,
        "needs_review": analysis.needs_review,
        "usage": analysis.usage,
        "tokens": _usage_tokens(analysis.usage),
    }


async def _analyze_masked(model: Any, config: Any, rec: dict[str, Any], detector: str) -> tuple[Any, dict[str, Any]]:
    from backend.app.llm.base import LLMError
    from backend.app.pipeline.analyze import EmailInput, classify, evaluate, extract
    from backend.app.pipeline.prompts import email_block

    from .pii.detectors import DETECTORS
    from .pii.masking import pseudonymize, reinsert

    text, subject = compose_text(rec), rec.get("subject") or ""
    if detector == "gold":
        spans_text = rec.get("pii_spans", [])  # Gold-Spans liegen nur über input_text
    else:
        spans_text = DETECTORS[detector](text)
    masked_text, mapping = pseudonymize(text, spans_text)
    masked_subject, mapping = pseudonymize(subject, [] if detector == "gold" else DETECTORS[detector](subject), mapping)
    email = EmailInput(text=masked_text, subject=masked_subject or None)
    block = email_block(email.text, email.subject, None)
    classification = await classify(model, config, email, block)
    category = classification.get("category")
    if config.category(category) is None:
        if not config.fallback_category:
            raise LLMError(f"Modell lieferte unbekannte Kategorie '{category}'")
        category = config.fallback_category
        classification["confidence"] = "low"
    extraction = await extract(model, config, category, email, block, None)
    extraction = {**extraction, "summary": reinsert(extraction.get("summary"), mapping),
                  "fields": reinsert(extraction.get("fields") or {}, mapping)}
    original_block = email_block(text, subject or None, None)
    analysis = await asyncio.to_thread(evaluate, config, category, classification, extraction, original_block)
    analysis.usage = {"classify": classification.get("_usage", {}), "extract": extraction.get("_usage", {}),
                      "model_id": model.model_id}
    return analysis, {"masked_values": len(mapping), "masked_text_preview": masked_text[:300]}


async def predict(model: Any, config: Any, rec: dict[str, Any], mask: str | None = None,
                  timeout: float = DEFAULT_TIMEOUT) -> dict[str, Any]:
    from backend.app.pipeline.analyze import EmailInput, analyze

    out: dict[str, Any] = {"id": rec["id"], "model_id": model.model_id, "mask": mask or "none",
                           "timestamp": datetime.now().isoformat(timespec="seconds")}
    start = time.perf_counter()
    try:
        if mask and mask != "none":
            analysis, extra = await asyncio.wait_for(_analyze_masked(model, config, rec, mask), timeout)
            out.update(extra)
        else:
            email = EmailInput(text=compose_text(rec), subject=rec.get("subject") or None)
            analysis = await asyncio.wait_for(analyze(model, config, email), timeout)
        out["latency_ms"] = round((time.perf_counter() - start) * 1000, 1)
        out["status"] = "success"
        out.update(_analysis_to_prediction(analysis))
    except asyncio.TimeoutError:
        out.update(status="error", error=f"Timeout nach {timeout:.0f}s", latency_ms=round((time.perf_counter() - start) * 1000, 1))
    except Exception as exc:  # noqa: BLE001 - die Auswertung läuft weiter, der Fehler zählt
        out.update(status="error", error=f"{type(exc).__name__}: {str(exc)[:300]}",
                   latency_ms=round((time.perf_counter() - start) * 1000, 1))
    return out


def _json_default(value: Any) -> Any:
    if hasattr(value, "isoformat"):
        return value.isoformat()
    return str(value)


async def run(records: list[dict[str, Any]], model_id: str, out_file: Path, mask: str | None = None,
              concurrency: int = 1, with_injection: bool = True, progress: bool = True) -> list[dict[str, Any]]:
    """Vorhersagen schreiben (JSONL, fortsetzbar: vorhandene IDs werden übersprungen)."""
    from backend.app.llm.registry import get_model

    from .profile import eval_profile

    config = eval_profile(with_injection)
    model = get_model(model_id)
    out_file.parent.mkdir(parents=True, exist_ok=True)
    done = {p["id"]: p for p in read_jsonl(out_file)} if out_file.exists() else {}
    todo = [r for r in records if r["id"] not in done]
    sem = asyncio.Semaphore(concurrency)
    lock = asyncio.Lock()
    counter = {"n": 0}
    started = time.perf_counter()

    async def one(rec: dict[str, Any]) -> None:
        async with sem:
            pred = await predict(model, config, rec, mask)
        async with lock:
            with out_file.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(pred, ensure_ascii=False, default=_json_default) + "\n")
            done[rec["id"]] = pred
            counter["n"] += 1
            if progress and (counter["n"] % 10 == 0 or counter["n"] == len(todo)):
                rate = (time.perf_counter() - started) / counter["n"]
                print(f"  {counter['n']}/{len(todo)}  ({rate:.1f} s/Mail, Rest ~{rate * (len(todo) - counter['n']) / 60:.0f} min)",
                      flush=True)

    await asyncio.gather(*(one(r) for r in todo))
    return [done[r["id"]] for r in records if r["id"] in done]


def load_records(splits_dir: Path, splits: Iterable[str], track: str = "extraction",
                 sources: list[str] | None = None) -> list[dict[str, Any]]:
    out = []
    for split in splits:
        for rec in read_jsonl(splits_dir / f"{split}.jsonl"):
            if track in rec["tracks"] and (not sources or rec["source"] in sources):
                out.append(rec)
    return out
