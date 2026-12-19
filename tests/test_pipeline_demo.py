"""Die Demo-Mails laufen mit den Aufnahmen durch die echte Pipeline (ohne Netz)."""
from __future__ import annotations

import asyncio

import pytest

from backend.app.demo.samples import SAMPLES
from backend.app.demo.usecases import DEMO_USE_CASES
from backend.app.llm.registry import get_model
from backend.app.pipeline.analyze import EmailInput, analyze
from backend.app.usecases.config import UseCaseConfig

CONFIGS = {spec["slug"]: spec for spec in DEMO_USE_CASES}

# (Use-Case, Index) -> erwartete Kategorie, Priorität, Prüfgründe
EXPECTED = {
    ("versicherung-schaden", 0): ("damage", "high", []),
    ("versicherung-schaden", 1): ("liability", "high", []),
    ("versicherung-schaden", 2): ("medical", "urgent", ["missing_required"]),
    ("versicherung-schaden", 3): ("damage", "urgent", []),
    ("versicherung-schaden", 4): ("other", "low", ["fallback_category", "missing_required", "manual_approval"]),
    ("kundenservice", 0): ("shipment_status", "low", []),
    ("kundenservice", 1): ("complaint", "high", ["always_review"]),
    ("kundenservice", 2): ("question", "medium", []),
    ("kundenservice", 3): ("cancellation", "high", ["always_review"]),
    ("kundenservice", 4): ("shipment_status", "low", ["missing_required"]),
    ("bestellung-erp", 0): ("order", "medium", []),
    ("bestellung-erp", 1): ("order", "medium", ["low_confidence"]),
    ("bestellung-erp", 2): ("order_change", "high", ["manual_approval"]),
    ("bestellung-erp", 3): ("inquiry", "medium", []),
    ("bestellung-erp", 4): ("order", "medium", ["missing_required"]),
}


def _connectorless(spec):
    config = dict(spec["config"])
    config["categories"] = [{**c, "connector_ids": [1]} for c in config["categories"]]
    return UseCaseConfig.model_validate(config)


@pytest.mark.parametrize("key", sorted(EXPECTED), ids=lambda k: f"{k[0]}-{k[1]}")
def test_demo_sample(key):
    slug, index = key
    sample = SAMPLES[slug][index]
    config = _connectorless(CONFIGS[slug])
    email = EmailInput(text=sample["text"], subject=sample["subject"], sender_email=sample["sender_email"],
                       sender_name=sample["sender_name"])
    analysis = asyncio.run(analyze(get_model("mock"), config, email, use_case={"slug": slug, "name": slug}))
    category, priority, reasons = EXPECTED[key]
    assert analysis.category == category
    assert analysis.priority == priority
    assert sorted(analysis.review_reasons) == sorted(reasons), analysis.review_reasons
    assert analysis.payload and not analysis.mapping_error
    # Jede belegte Angabe muss in der Mail stehen (sonst stimmen die Aufnahmen nicht)
    for name, field in analysis.fields.items():
        if field.value not in (None, []) and field.evidence:
            assert field.evidence_found, f"{slug}#{index} {name}: Beleg nicht gefunden: {field.evidence!r}"


def test_unknown_mail_uses_heuristic_and_goes_to_review():
    config = _connectorless(CONFIGS["kundenservice"])
    email = EmailInput(text="Mein Paket ist nicht angekommen, bitte um Hilfe. Lieferung fehlt.")
    analysis = asyncio.run(analyze(get_model("mock"), config, email))
    assert analysis.category == "shipment_status"
    assert "low_confidence" in analysis.review_reasons


def test_order_positions_are_typed():
    config = _connectorless(CONFIGS["bestellung-erp"])
    sample = SAMPLES["bestellung-erp"][0]
    analysis = asyncio.run(analyze(get_model("mock"), config, EmailInput(text=sample["text"])))
    lines = analysis.payload["lines"]
    assert lines[0] == {"article_number": "AX-200", "description": "Montageschiene 2 m", "quantity": 40.0, "unit": "stk"}
    assert analysis.payload["requested_delivery"] == "2026-12-23"
