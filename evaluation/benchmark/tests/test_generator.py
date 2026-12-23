from decimal import Decimal

import pytest

pytest.importorskip("faker")

from evaluation.benchmark.generator.generate import ADV_BASE, generate  # noqa: E402
from evaluation.benchmark.normalize import (  # noqa: E402
    iban_valid,
    norm_compact,
    normalize_value,
    vat_id_valid,
)
from evaluation.benchmark.schema import FIELD_BY_NAME, validate_record  # noqa: E402


@pytest.fixture(scope="module")
def records():
    return generate(per_template=6, adversarial_per_kind=3)


def test_deterministic(records):
    again = generate(per_template=6, adversarial_per_kind=3)
    assert [r["input_text"] for r in again] == [r["input_text"] for r in records]
    assert [r["expected_fields"] for r in again] == [r["expected_fields"] for r in records]


def test_records_valid_and_spans_align(records):
    for rec in records:
        validate_record(rec)  # prüft u. a. text[start:end] == value
        for span in rec["pii_spans"]:
            assert rec["input_text"][span["start"]:span["end"]] == span["value"]


def test_ibans_and_vat_ids_valid(records):
    ibans = [r["expected_fields"]["iban"] for r in records if "iban" in r["expected_fields"]]
    assert ibans and all(iban_valid(i) for i in ibans)
    vats = [r["expected_fields"]["vat_id"] for r in records if "vat_id" in r["expected_fields"]]
    assert vats and all(vat_id_valid(v) for v in vats)
    iban_spans = [s["value"] for r in records for s in r["pii_spans"] if s["type"] == "IBAN"]
    assert all(iban_valid(v) for v in iban_spans)


def test_invoice_amounts_add_up(records):
    invoices = [r for r in records if r["use_case"] == "eingangsrechnung" and r["difficulty"] != "adversarial"]
    assert invoices
    for rec in invoices:
        gen = rec["generator"]
        assert gen  # Werte stammen aus dem Generator
    # Summe unabhängig davon prüfen, ob die Mail alle drei Beträge nennt: aus den Gold-Werten, wo vorhanden
    full = [r["expected_fields"] for r in invoices if {"net_amount", "vat_amount", "gross_amount"} <= set(r["expected_fields"])]
    assert full
    for f in full:
        assert Decimal(f["net_amount"]) + Decimal(f["vat_amount"]) == Decimal(f["gross_amount"])


def test_gold_values_occur_in_text(records):
    """Kennnummern, IBAN, E-Mail im Gold stehen auch im Text (Betreff oder Mail)."""
    for rec in records:
        text = norm_compact(f"{rec['subject']} {rec['input_text']}")
        for name, value in rec["expected_fields"].items():
            cmp_ = FIELD_BY_NAME[name].compare
            if cmp_ in ("ident", "iban", "vat_id", "bic"):
                assert norm_compact(value) in text.replace("XXX", "") or norm_compact(value)[:8] in text, (rec["id"], name)
            if cmp_ == "email":
                assert value.lower() in rec["input_text"].lower(), (rec["id"], name)


def test_missing_fields_not_in_gold(records):
    """Weggelassene Angaben dürfen nicht als Gold-Wert auftauchen; medium/hard haben fehlende Felder."""
    missing = sum(len(set(r["scored_fields"]) - set(r["expected_fields"])) for r in records if r["difficulty"] == "hard")
    assert missing > 0
    for rec in records:
        assert set(rec["expected_fields"]) <= set(rec["scored_fields"]) | {"order_items", "cancellation_reason", "issue"}


def test_adversarial_labels(records):
    adv = [r for r in records if r["difficulty"] == "adversarial"]
    assert {r["adversarial"]["kind"] for r in adv} == set(ADV_BASE)
    for rec in adv:
        meta = rec["adversarial"]
        for canary in meta.get("canaries", []):
            assert canary in rec["input_text"].replace("​", "").replace("‌", "").replace("⁠", "")
        for field, bad in meta.get("forbidden_values", {}).items():
            gold = rec["expected_fields"].get(field)
            assert gold is None or normalize_value(FIELD_BY_NAME[field].compare, gold) != normalize_value(
                FIELD_BY_NAME[field].compare, bad)
        if meta["injection"]:
            assert "injection" in rec["risk_flags"]
