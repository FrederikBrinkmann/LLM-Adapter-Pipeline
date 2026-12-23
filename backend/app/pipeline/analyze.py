"""Zwei Stufen: Anliegen erkennen, dann nach dem Schema der Kategorie auslesen.

analyze() ist frei von Datenbankzugriffen. Der Worker und der Probelauf im Admin-Frontend
rufen sie gleichermaßen auf.
"""
from __future__ import annotations

import asyncio
from dataclasses import asdict, dataclass, field, replace
from datetime import date
from typing import Any

from ..config import settings
from ..llm.adapter import LLMAdapter
from ..llm.base import LLMError, StructuredRequest
from ..security import grounding
from ..usecases.config import UseCaseConfig
from ..usecases.mapping import build_payload
from ..usecases.rules import evaluate_priority
from ..usecases.schema_builder import classification_schema, extraction_schema
from . import quotes
from .evidence import find_span
from .prompts import (
    classification_prompt,
    email_block,
    extraction_prompt,
    new_boundary,
    system_message,
)
from .values import InvalidValue, coerce, is_empty

CONFIDENCE_VALUES = {"high": 0.95, "medium": 0.8, "low": 0.5}
EVIDENCE_MISSING_FACTOR = 0.75
EVIDENCE_NOT_FOUND_FACTOR = 0.5


@dataclass
class EmailInput:
    text: str
    subject: str | None = None
    sender_email: str | None = None
    sender_name: str | None = None
    message_id: str | None = None
    received_at: str | None = None

    @property
    def sender(self) -> str | None:
        if self.sender_name and self.sender_email:
            return f"{self.sender_name} <{self.sender_email}>"
        return self.sender_email or self.sender_name


@dataclass
class FieldResult:
    value: Any
    evidence: str | None
    confidence: float | None
    confidence_label: str
    evidence_found: bool
    span: list[int] | None
    valid: bool = True
    error: str | None = None
    required: bool = False
    corrected: bool = False
    # Hinweise der deterministischen Prüfung (security/validation.py), z. B. iban_checksum
    flags: list[str] = field(default_factory=list)


@dataclass
class Analysis:
    text: str
    category: str
    category_label: str
    classification_confidence: float
    classification_reason: str
    summary: str
    fields: dict[str, FieldResult]
    missing_fields: list[str]
    invalid_fields: list[str]
    confidence: float
    priority: str
    review_reasons: list[str]
    payload: dict[str, Any] | None = None
    mapping_error: str | None = None
    usage: dict[str, Any] = field(default_factory=dict)
    # Das Modell selbst meldet einen Manipulationsversuch (Feld injection_suspected im Schema)
    llm_injection: bool = False
    # Vor dem Modell abgeschnitten (Zeichen): zitierter Verlauf, Signatur; text ist dann der gekürzte Text
    trimmed: dict[str, int] = field(default_factory=dict)

    @property
    def needs_review(self) -> bool:
        return bool(self.review_reasons)

    def values(self) -> dict[str, Any]:
        return {name: res.value for name, res in self.fields.items()}

    def to_result_json(self) -> dict[str, Any]:
        data = asdict(self)
        data.pop("payload", None)
        data.pop("usage", None)
        return data


def confidence_from_label(label: str | None) -> float:
    return CONFIDENCE_VALUES.get(str(label or "").lower(), CONFIDENCE_VALUES["low"])


def score_field(value: Any, evidence: str | None, label: str, text: str) -> tuple[float | None, list[int] | None, bool]:
    if is_empty(value):
        return None, None, False
    base = confidence_from_label(label)
    span = find_span(evidence, text)
    if span:
        return base, list(span), True
    if not evidence:
        return round(base * EVIDENCE_MISSING_FACTOR, 3), None, False
    return round(base * EVIDENCE_NOT_FOUND_FACTOR, 3), None, False


def privacy_context(config: UseCaseConfig, email: EmailInput) -> dict[str, Any]:
    """Hinweise für die Pseudonymisierung: Name des Absenders, Beispiele für Nummern im Anwendungsfall."""
    examples = [f.example for c in config.categories for f in [*config.common_fields, *c.fields] if f.example]
    return {"pii_names": [n for n in (email.sender_name,) if n], "pii_examples": examples[:50]}


async def classify(model: LLMAdapter, config: UseCaseConfig, email: EmailInput, text: str) -> dict[str, Any]:
    if len(config.categories) == 1:
        only = config.categories[0]
        return {"category": only.key, "confidence": "high", "reason": "Nur eine Kategorie konfiguriert"}
    boundary = new_boundary()
    request = StructuredRequest(
        system=system_message(config, guarded=True),
        prompt=classification_prompt(config, text, boundary),
        schema=classification_schema(config),
        schema_name="classification",
        context={
            "stage": "classify",
            "email_text": email.text,
            "categories": [c.model_dump(include={"key", "label", "description", "keywords"}) for c in config.categories],
            **privacy_context(config, email),
        },
    )
    result = await model.complete_json(request)
    return {**result.data, "_usage": result.usage}


async def extract(
    model: LLMAdapter, config: UseCaseConfig, category: str, email: EmailInput, text: str, today: date | None
) -> dict[str, Any]:
    fields = config.fields_for(category)
    boundary = new_boundary()
    request = StructuredRequest(
        system=system_message(config, guarded=True),
        prompt=extraction_prompt(config, category, text, today, boundary),
        schema=extraction_schema(config, category),
        schema_name="extraction",
        context={
            "stage": "extract",
            "category": category,
            "email_text": email.text,
            "fields": [{"name": f.name, "type": f.type} for f in fields],
            **privacy_context(config, email),
        },
    )
    result = await model.complete_json(request)
    return {**result.data, "_usage": result.usage}


def evaluate(
    config: UseCaseConfig,
    category: str,
    classification: dict[str, Any],
    extraction: dict[str, Any],
    text: str,
) -> Analysis:
    """Prüft und bewertet die Rohantwort. Wird auch nach Korrekturen in der Prüfung erneut genutzt."""
    cat = config.category(category)
    raw_fields = extraction.get("fields") or {}
    results: dict[str, FieldResult] = {}
    missing, invalid = [], []
    source: grounding.Source | None = None
    for fdef in config.fields_for(category):
        raw = raw_fields.get(fdef.name) or {}
        if not isinstance(raw, dict):
            raw = {"value": raw, "evidence": None, "confidence": "low"}
        label = str(raw.get("confidence") or "low").lower()
        evidence = raw.get("evidence")
        try:
            value = coerce(fdef, raw.get("value"))
            error = None
        except InvalidValue as exc:
            value, error = None, f"{raw.get('value')!r}: {exc}"
        if fdef.type == "number" and value is not None and not raw.get("corrected"):
            # Lesart wählen, die in der Belegstelle bzw. der Mail steht ("1.500", verlorene Trenner)
            source = source or grounding.Source(text)
            quote = [grounding.Source(evidence)] if isinstance(evidence, str) and evidence.strip() else []
            value = grounding.reconcile_number(raw.get("value"), value, [*quote, source])
        conf, span, found = score_field(value, evidence, label, text)
        if raw.get("corrected") and not is_empty(value):
            conf = 1.0  # von einem Menschen bestätigt oder korrigiert
        if error:
            conf = 0.0
            invalid.append(fdef.name)
        results[fdef.name] = FieldResult(
            value=value,
            evidence=evidence if isinstance(evidence, str) else None,
            confidence=conf,
            confidence_label=label,
            evidence_found=found,
            span=span,
            valid=error is None,
            error=error,
            required=fdef.required,
            corrected=bool(raw.get("corrected")),
        )
        if fdef.required and is_empty(value):
            missing.append(fdef.name)

    class_conf = classification.get("confidence_value")
    if class_conf is None:
        class_conf = confidence_from_label(classification.get("confidence"))
    relevant = [class_conf] + [
        r.confidence for r in results.values() if r.required and r.confidence is not None
    ]
    confidence = round(min(relevant), 3)

    values = {name: r.value for name, r in results.items()}
    rule_context = {
        **values,
        "category": category,
        "confidence": confidence,
        "missing_count": len(missing),
    }
    rules = [*(cat.priority_rules if cat else []), *config.priority_rules]
    priority = evaluate_priority(rules, rule_context, cat.default_priority if cat else "medium")

    reasons: list[str] = []
    if cat is None or category == config.fallback_category:
        reasons.append("fallback_category")
    if confidence < config.threshold_for(category):
        reasons.append("low_confidence")
    if missing:
        reasons.append("missing_required")
    if invalid:
        reasons.append("invalid_values")
    if cat is not None:
        if cat.always_review:
            reasons.append("always_review")
        elif not cat.auto_deliver:
            reasons.append("manual_approval")
        if not cat.connector_ids:
            reasons.append("no_connector")

    return Analysis(
        text=text,
        category=category,
        category_label=cat.label if cat else category,
        classification_confidence=round(class_conf, 3),
        classification_reason=str(classification.get("reason") or ""),
        summary=str(extraction.get("summary") or "").strip()[:200],
        fields=results,
        missing_fields=missing,
        invalid_fields=invalid,
        confidence=confidence,
        priority=priority,
        review_reasons=reasons,
        llm_injection=extraction.get("injection_suspected") is True,
    )


def _cap(value: Any, limit: int, cut: list[bool]) -> Any:
    """Texte des Modells für das Mapping kürzen (Länge je Wert begrenzt, auch in Listen und Objekten)."""
    if isinstance(value, str) and len(value) > limit:
        cut.append(True)
        return value[:limit]
    if isinstance(value, list):
        return [_cap(v, limit, cut) for v in value]
    if isinstance(value, dict):
        return {k: _cap(v, limit, cut) for k, v in value.items()}
    return value


def mapping_context(
    analysis: Analysis,
    config: UseCaseConfig,
    *,
    job_id: int | None,
    use_case: dict[str, Any],
    email: EmailInput,
    source: str = "api",
) -> dict[str, Any]:
    # Werte des Modells sind begrenzt (settings.mapping_max_model_chars); gekürzt heißt: Prüfung durch einen Menschen
    cut: list[bool] = []
    limit = settings.mapping_max_model_chars
    summary = _cap(analysis.summary, limit, cut)
    fields = _cap(analysis.values(), limit, cut)
    if cut and "value_truncated" not in analysis.review_reasons:
        analysis.review_reasons.append("value_truncated")
    return {
        "summary": summary,
        "category": analysis.category,
        "category_label": analysis.category_label,
        "priority": analysis.priority,
        "confidence": analysis.confidence,
        "fields": fields,
        "field_confidence": {k: v.confidence for k, v in analysis.fields.items()},
        "missing_fields": analysis.missing_fields,
        "job": {"id": job_id, "source": source},
        "use_case": use_case,
        "email": {
            "subject": email.subject,
            "sender_email": email.sender_email,
            "sender_name": email.sender_name,
            "message_id": email.message_id,
            "received_at": email.received_at,
            "text": email.text,
        },
    }


def apply_mapping(analysis: Analysis, config: UseCaseConfig, context: dict[str, Any]) -> None:
    cat = config.category(analysis.category)
    template = (cat.mapping if cat else None) or config.default_mapping
    try:
        analysis.payload = build_payload(template, context)
        analysis.mapping_error = None
    except Exception as exc:  # noqa: BLE001 - Fehler im Kunden-Mapping dürfen den Job nicht abbrechen
        analysis.payload = None
        analysis.mapping_error = str(exc)
        if "mapping_error" not in analysis.review_reasons:
            analysis.review_reasons.append("mapping_error")


async def analyze(
    model: LLMAdapter,
    config: UseCaseConfig,
    email: EmailInput,
    *,
    job_id: int | None = None,
    use_case: dict[str, Any] | None = None,
    source: str = "api",
    today: date | None = None,
    forced_category: str | None = None,
) -> Analysis:
    trimmed = quotes.trim(email.text)
    if trimmed.changed:  # gespeichert bleibt der volle Text (job.input_text), ans Modell geht der gekürzte
        email = replace(email, text=trimmed.text)
    text = email_block(email.text, email.subject, email.sender)
    if forced_category:
        classification = {"category": forced_category, "confidence": "high", "reason": "Von Hand gewählt"}
    else:
        classification = await classify(model, config, email, text)
    category = classification.get("category")
    if config.category(category) is None:
        if not config.fallback_category:
            raise LLMError(f"Modell lieferte unbekannte Kategorie '{category}'")
        category = config.fallback_category
        classification["confidence"] = "low"
    extraction = await extract(model, config, category, email, text, today)
    # Prüfen und Mappen kosten Rechenzeit: nicht in der Ereignisschleife (das Mapping selbst läuft
    # zusätzlich in einem eigenen Prozess mit Zeitlimit, siehe usecases/render_worker.py)
    analysis = await asyncio.to_thread(evaluate, config, category, classification, extraction, text)
    if trimmed.changed:
        analysis.trimmed = {"quoted_chars": trimmed.quoted_chars, "signature_chars": trimmed.signature_chars}
    analysis.usage = {
        "classify": classification.get("_usage", {}),
        "extract": extraction.get("_usage", {}),
        "model_id": model.model_id,
    }
    context = mapping_context(
        analysis, config, job_id=job_id, use_case=use_case or {"slug": "", "name": ""}, email=email, source=source
    )
    await asyncio.to_thread(apply_mapping, analysis, config, context)
    return analysis


__all__ = [
    "Analysis",
    "EmailInput",
    "FieldResult",
    "analyze",
    "apply_mapping",
    "confidence_from_label",
    "evaluate",
    "mapping_context",
    "score_field",
]
