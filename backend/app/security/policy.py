"""Nach dem Modell: Werte prüfen und festlegen, was ein Mensch sehen muss.

Das Modell füllt nur das Schema. Ob ein Vorgang automatisch zugestellt wird, entscheidet dieser
Code zusammen mit den Regeln des Anwendungsfalls. Zusätzliche Prüfgründe:

- injection_suspected: Quarantäne (Muster beim Eingang oder Meldung des Modells)
- spam_suspect: Spamfilter im Verdachtsbereich
- sender_caution: Absender-Vertrauen "Vorsicht" oder "verdächtig"
- high_risk: Bankverbindung, Zahlung, Löschung (security/risk.py)
- model_fallback: Modellfehler, Ersatzantwort aus der Demo-Aufzeichnung (LLM_PIPELINE_LLM_FALLBACK_TO_MOCK)
- check_failed: deterministische Prüfung eines Werts fehlgeschlagen (security/validation.py) oder
  Wert steht nicht in der Mail (security/grounding.py)
"""
from __future__ import annotations

from typing import Any

from sqlmodel import Session, select

from ..db import Job
from . import grounding, risk, validation

SECURITY_REASONS = ("injection_suspected", "spam_suspect", "sender_caution", "high_risk", "check_failed",
                    "model_fallback")
UNSURE_CONFIDENCE = 0.3


def known_ibans(session: Session, job: Job) -> set[str]:
    """IBANs aus früheren Vorgängen desselben Absenders im Mandanten."""
    if not job.sender_email:
        return set()
    rows = session.exec(
        select(Job.result_json).where(Job.tenant_id == job.tenant_id, Job.sender_email == job.sender_email,
                                      Job.id != job.id).order_by(Job.id.desc()).limit(200)
    ).all()
    found: set[str] = set()
    for result in rows:
        for item in ((result or {}).get("fields") or {}).values():
            value = item.get("value") if isinstance(item, dict) else None
            if isinstance(value, str):
                found.update(validation.find_ibans(value))
    return found


def used_fallback(usage: dict[str, Any] | None) -> bool:
    """Ob eine Stufe statt des Modells die Demo-Aufzeichnung genutzt hat."""
    return any(isinstance(stage, dict) and stage.get("fallback_from") for stage in (usage or {}).values())


def apply(analysis: Any, config: Any, security: dict[str, Any], *, known: set[str] | None = None,
          fallback: bool = False) -> dict[str, Any]:
    """Ergänzt analysis (Felder und Prüfgründe) und liefert die neuen Einträge für job.security."""
    types = {f.name: f.type for f in config.fields_for(analysis.category)}
    values = {name: res.value for name, res in analysis.fields.items()}
    flags = validation.check_fields(values, types)
    # Von Menschen korrigierte Werte müssen nicht in der Mail stehen (z. B. IBAN aus den Stammdaten)
    machine = {name: value for name, value in values.items() if not analysis.fields[name].corrected}
    for name, items in grounding.check(machine, types, analysis.text).items():
        flags[name] = [*flags.get(name, []), *items]
    for name, res in analysis.fields.items():
        res.flags = flags.get(name, [])
        if res.flags and res.confidence is not None:
            res.confidence = min(res.confidence, UNSURE_CONFIDENCE)
    injection = security.get("injection") or {}
    trust = security.get("sender_trust")
    spam = security.get("spam") or {}
    cat = config.category(analysis.category)
    risk_codes = risk.assess(
        category_key=analysis.category, category_label=cat.label if cat else analysis.category,
        text=analysis.text, field_values={n: r.value for n, r in analysis.fields.items()},
        injection_reasons=injection.get("reasons") or [], known_ibans=known or set(), trust=trust,
    )
    suspected = bool(injection.get("suspected")) or analysis.llm_injection
    reasons = [r for r in analysis.review_reasons if r not in SECURITY_REASONS]
    if suspected:
        reasons.append("injection_suspected")
    if spam.get("verdict") == "suspect":
        reasons.append("spam_suspect")
    if trust and trust.get("review_required"):
        reasons.append("sender_caution")
    if risk_codes:
        reasons.append("high_risk")
    if flags:
        reasons.append("check_failed")
    if fallback:
        reasons.append("model_fallback")
    analysis.review_reasons = reasons
    return {"risk": risk_codes, "llm_reported": analysis.llm_injection,
            "checks": {name: items for name, items in flags.items()}, "quarantine": suspected}


__all__ = ["SECURITY_REASONS", "apply", "known_ibans", "used_fallback"]
