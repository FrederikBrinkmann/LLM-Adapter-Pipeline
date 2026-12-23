"""Zahlen und leere Werte aus dem Modell (Befunde aus dem Benchmark, evaluation/results/benchmark/).

- Qwen3-8B machte aus "10.812,13" bei JSON-Zahlen 1081213: Zahlenfelder gehen jetzt als Text ans Modell,
  values.parse_number liest deutsche und englische Schreibweisen, grounding.reconcile_number wählt die
  Lesart, die in der Mail steht.
- Modelle schreiben statt null oft "null", "None", "n/a", "-" oder "unbekannt".
"""
from __future__ import annotations

import pytest

from backend.app.pipeline.analyze import evaluate
from backend.app.pipeline.values import InvalidValue, coerce, number_readings, parse_number
from backend.app.security import grounding
from backend.app.usecases.config import FieldDef, UseCaseConfig
from backend.app.usecases.schema_builder import extraction_schema


@pytest.mark.parametrize("raw,expected", [
    # deutsch
    ("10.812,13", 10812.13), ("10.812,13 €", 10812.13), ("EUR 1.234,56", 1234.56), ("4.800", 4800),
    ("12,5", 12.5), ("0,99", 0.99), ("1.234.567", 1234567), ("12.345.678,90", 12345678.9), ("1.234,-", 1234),
    ("1.234,--", 1234), ("1 234,56", 1234.56), ("−12,50", -12.5), ("-1.500,00", -1500),
    # englisch
    ("10,812.13", 10812.13), ("1,234.56", 1234.56), ("1,234,567", 1234567), ("$ 0.5", 0.5), ("1'234.50", 1234.5),
    # ohne Trenner und Grenzfälle
    ("1081213", 1081213), ("1.081213", 1.081213), (" 65000 ", 65000), (3, 3), (2.5, 2.5),
    ("10.812,13 (netto 9.086,66)", 10812.13),
])
def test_parse_number_formats(raw, expected):
    assert parse_number(raw) == pytest.approx(expected)


@pytest.mark.parametrize("raw", ["viel", "1.2.3", "1,2,3", "12,34.56,7", "", True, float("nan")])
def test_parse_number_rejects(raw):
    with pytest.raises(InvalidValue):
        parse_number(raw)


def test_number_readings_only_for_ambiguous_texts():
    assert number_readings("4.800") == [4800, 4.8]
    assert number_readings("12,500") == [12.5, 12500]
    assert number_readings("10.812,13") == [10812.13]
    assert number_readings("0,99") == [0.99]
    assert number_readings("1.081213") == [1.081213]
    assert number_readings(1081213) == [1081213]


@pytest.mark.parametrize("raw,parsed,text,expected", [
    ("10.812,13", 10812.13, "Betrag: 10.812,13 EUR", 10812.13),
    (1081213, 1081213.0, "Betrag: 10.812,13 EUR", 10812.13),  # Modell hat die Trenner verloren
    ("1.081213", 1.081213, "Summe 10.812,13 €", 10812.13),
    ("1081213", 1081213.0, "Summe 10,812.13 USD", 10812.13),
    ("12,500", 12.5, "Total amount: 12,500 USD", 12.5),  # beide Lesarten stehen im Text: die übliche bleibt
    ("1.500", 1500.0, "Menge 1,5 Liter", 1.5),
    ("999", 999.0, "Betrag: 10.812,13 EUR", 999.0),  # nichts passt: Wert bleibt, Belegprüfung meldet ihn
    ("1081213", 1081213.0, "10.812,13 oder 108.121,3", 1081213.0),  # Ziffern mehrdeutig: nicht raten
])
def test_reconcile_number(raw, parsed, text, expected):
    assert grounding.reconcile_number(raw, parsed, [grounding.Source(text)]) == pytest.approx(expected)


def _config() -> UseCaseConfig:
    return UseCaseConfig.model_validate({
        "categories": [{"key": "rechnung", "label": "Rechnung", "fields": [
            {"name": "betrag", "label": "Betrag", "type": "number"},
            {"name": "anzahl", "label": "Anzahl", "type": "integer"},
            {"name": "lieferant", "label": "Lieferant", "type": "string"},
            {"name": "status", "label": "Status", "type": "enum", "enum_values": ["offen", "bezahlt"]},
            {"name": "datum", "label": "Datum", "type": "date"},
            {"name": "positionen", "label": "Positionen", "type": "list",
             "item_fields": [{"name": "text", "type": "string"}, {"name": "preis", "type": "number"}]},
        ]}],
    })


def test_number_fields_go_to_the_model_as_text():
    fields = extraction_schema(_config(), "rechnung")["properties"]["fields"]["properties"]
    for name in ("betrag", "anzahl"):
        value = fields[name]["properties"]["value"]
        assert value["type"] == ["string", "null"]
        assert "wörtlich" in value["description"] and "10.812,13" in value["description"]
    item = fields["positionen"]["properties"]["value"]["items"]["properties"]["preis"]
    assert item["type"] == ["string", "null"]


def test_evaluate_reads_amount_like_in_the_mail():
    text = "Rechnung Nr. 4711\nGesamtbetrag: 10.812,13 EUR\n3 Positionen"
    extraction = {"summary": "Rechnung", "fields": {
        "betrag": {"value": 1081213, "evidence": "Gesamtbetrag: 10.812,13 EUR", "confidence": "high"},
        "anzahl": {"value": "3", "evidence": "3 Positionen", "confidence": "high"},
    }}
    analysis = evaluate(_config(), "rechnung", {"category": "rechnung", "confidence": "high"}, extraction, text)
    assert analysis.fields["betrag"].value == 10812.13
    assert analysis.fields["anzahl"].value == 3
    as_text = {**extraction, "fields": {"betrag": {"value": "10.812,13", "evidence": None, "confidence": "high"}}}
    assert evaluate(_config(), "rechnung", {"category": "rechnung", "confidence": "high"}, as_text,
                    text).fields["betrag"].value == 10812.13


@pytest.mark.parametrize("word", ["null", "NULL", "None", "n/a", "N/A", "-", " – ", "unbekannt", "Unbekannt", "  "])
def test_placeholder_words_count_as_empty(word):
    config = _config()
    for fdef in config.fields_for("rechnung"):
        assert coerce(fdef, word) is None, (fdef.name, word)


def test_placeholder_words_only_as_whole_value():
    string = FieldDef(name="lieferant", type="string")
    assert coerce(string, "Unbekannt GmbH") == "Unbekannt GmbH"
    assert coerce(string, "Null-Emission AG") == "Null-Emission AG"
    assert coerce(FieldDef(name="betrag", type="number"), "-5") == -5
    items = FieldDef(name="pos", type="list", item_fields=[{"name": "text", "type": "string"},
                                                          {"name": "preis", "type": "number"}])
    assert coerce(items, [{"text": "Kabel", "preis": "n/a"}, {"text": "null", "preis": "None"}]) == [
        {"text": "Kabel", "preis": None}]
    assert coerce(items, "null") is None


def test_placeholder_words_do_not_count_as_missing_required_value_error():
    config = UseCaseConfig.model_validate({"categories": [{"key": "a", "label": "A", "fields": [
        {"name": "iban", "label": "IBAN", "type": "string", "required": True},
        {"name": "status", "label": "Status", "type": "enum", "enum_values": ["offen"]}]}]})
    extraction = {"summary": "x", "fields": {"iban": {"value": "None", "evidence": None, "confidence": "low"},
                                             "status": {"value": "null", "evidence": None, "confidence": "low"}}}
    analysis = evaluate(config, "a", {"category": "a", "confidence": "high"}, extraction, "Hallo")
    assert analysis.missing_fields == ["iban"] and analysis.invalid_fields == []
