from __future__ import annotations

import pytest
from pydantic import ValidationError

from backend.app.demo.usecases import DEMO_USE_CASES
from backend.app.pipeline.evidence import find_span
from backend.app.pipeline.values import InvalidValue, parse_date, parse_number
from backend.app.usecases.config import UseCaseConfig
from backend.app.usecases.mapping import render_mapping
from backend.app.usecases.rules import evaluate_priority
from backend.app.usecases.schema_builder import classification_schema, extraction_schema


def _configs():
    return [UseCaseConfig.model_validate(spec["config"]) for spec in DEMO_USE_CASES]


def _assert_strict(schema: dict, path: str = "$") -> None:
    """Prüft die Regeln des strikten OpenAI-Modus rekursiv."""
    types = schema.get("type")
    if types == "object" or (isinstance(types, list) and "object" in types):
        props = schema.get("properties", {})
        assert schema.get("additionalProperties") is False, path
        assert sorted(schema.get("required", [])) == sorted(props), path
        for name, sub in props.items():
            _assert_strict(sub, f"{path}.{name}")
    if "items" in schema:
        _assert_strict(schema["items"], f"{path}[]")
    if "enum" in schema and isinstance(types, list) and "null" in types:
        assert None in schema["enum"], path


@pytest.mark.parametrize("config", _configs(), ids=[s["slug"] for s in DEMO_USE_CASES])
def test_schemas_are_openai_strict(config):
    _assert_strict(classification_schema(config))
    for cat in config.categories:
        _assert_strict(extraction_schema(config, cat.key))


def test_config_rejects_bad_input():
    base = DEMO_USE_CASES[0]["config"]
    with pytest.raises(ValidationError):
        UseCaseConfig.model_validate({**base, "categories": []})
    with pytest.raises(ValidationError):
        UseCaseConfig.model_validate({**base, "fallback_category": "gibts-nicht"})
    bad_field = {"key": "x", "label": "X", "fields": [{"name": "Bad Name", "type": "string"}]}
    with pytest.raises(ValidationError):
        UseCaseConfig.model_validate({**base, "categories": [bad_field]})
    enum_without_values = {"key": "x", "label": "X", "fields": [{"name": "kind", "type": "enum"}]}
    with pytest.raises(ValidationError):
        UseCaseConfig.model_validate({**base, "categories": [enum_without_values], "fallback_category": None})


def test_priority_rules_insurance():
    config = _configs()[0]
    rules = config.priority_rules
    assert evaluate_priority(rules, {"claim_amount": 65000, "category": "damage"}, "high") == "urgent"
    assert evaluate_priority(rules, {"claim_amount": 12000, "category": "damage"}, "high") == "high"
    assert evaluate_priority(rules, {"claim_amount": 900, "category": "other"}, "medium") == "low"
    assert evaluate_priority(rules, {"claim_amount": 900, "category": "damage"}, "high") == "high"
    assert evaluate_priority(rules, {"category": "medical"}, "urgent") == "urgent"


@pytest.mark.parametrize(
    "raw,expected",
    [("4.800", 4800), ("4.800,50 €", 4800.5), ("12,500", 12.5), ("1,234.56", 1234.56), (" 65000 ", 65000), (3, 3)],
)
def test_parse_number(raw, expected):
    assert parse_number(raw) == expected


def test_parse_date_and_errors():
    assert parse_date("14.12.2026") == "2026-12-14"
    assert parse_date("2026-12-14") == "2026-12-14"
    with pytest.raises(InvalidValue):
        parse_date("nächsten Dienstag")
    with pytest.raises(InvalidValue):
        parse_number("viel")


def test_find_span():
    text = "Unsere Police lautet\nVS-482913. Viele Grüße"
    assert find_span("Police lautet VS-482913", text) is not None  # Zeilenumbruch statt Leerzeichen
    start, end = find_span("vs-482913", text)
    assert text[start:end] == "VS-482913"
    assert find_span("Police lautet VS-48291e.", text) is not None  # kleiner Tippfehler
    assert find_span("Die Police lautet VS-999999", text) is None
    assert find_span(None, text) is None


def test_mapping_keeps_types_and_supports_expressions():
    context = {
        "summary": "Titel",
        "category": "complaint",
        "fields": {"amount": 12.5, "lines": [{"a": 1}], "name": None},
    }
    template = {
        "title": "Neu: {{ summary }}",
        "amount": "{{ fields.amount }}",
        "lines": "{{ fields.lines }}",
        "missing": "{{ fields.unknown }}",
        "queue": "{{ {'complaint': 'Reklamation'}.get(category, 'Support') }}",
        "name": "{{ fields.name or 'unbekannt' }}",
        "static": 3,
    }
    out = render_mapping(template, context)
    assert out == {
        "title": "Neu: Titel",
        "amount": 12.5,
        "lines": [{"a": 1}],
        "missing": None,
        "queue": "Reklamation",
        "name": "unbekannt",
        "static": 3,
    }


def test_mapping_sandbox_blocks_internals():
    from backend.app.usecases.mapping import MappingError

    with pytest.raises(MappingError):
        render_mapping({"x": "{{ ''.__class__.__mro__[1].__subclasses__() }}"}, {})
