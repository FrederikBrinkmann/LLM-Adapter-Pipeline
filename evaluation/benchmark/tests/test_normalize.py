from decimal import Decimal

import pytest

from evaluation.benchmark.normalize import (
    FUZZY_THRESHOLD,
    de_vat_check_digit,
    fuzzy_score,
    iban_valid,
    norm_bic,
    norm_iban,
    norm_phone,
    normalize_value,
    parse_amount,
    parse_date,
    parse_time,
    values_match,
    vat_id_valid,
)


def test_iban_checksum_and_normalization():
    assert iban_valid("DE89 3704 0044 0532 0130 00")
    assert iban_valid("de89370400440532013000")
    assert not iban_valid("DE89 3704 0044 0532 0130 01")
    assert norm_iban(" de89 3704-0044 0532 0130 00​") == "DE89370400440532013000"
    assert values_match("iban", "DE89 3704 0044 0532 0130 00", "DE89370400440532013000")
    assert not values_match("iban", "DE89370400440532013001", "DE89370400440532013000")


def test_bic_with_and_without_branch():
    assert norm_bic("COBADEFF") == "COBADEFFXXX"
    assert values_match("bic", "cobadeff xxx", "COBADEFF")


def test_vat_id_check_digit():
    assert vat_id_valid("DE136695976")  # bekanntes Beispiel mit gültiger Prüfziffer
    assert not vat_id_valid("DE136695975")
    assert de_vat_check_digit("13669597") == 6


@pytest.mark.parametrize("raw, expected", [
    ("1.234,50 €", Decimal("1234.50")), ("1234,50 EUR", Decimal("1234.50")), ("EUR 1,234.50", Decimal("1234.50")),
    ("€1,234.50", Decimal("1234.50")), ("1.234", Decimal("1234")), ("1,5", Decimal("1.5")), ("1 234,50 €", Decimal("1234.50")),
    ("1,234,567", Decimal("1234567")), (4800, Decimal("4800")), ("12.500,- €", Decimal("12500")), ("keine", None),
])
def test_amount_parsing(raw, expected):
    assert parse_amount(raw) == expected


def test_amount_tolerance():
    assert values_match("amount", 100.004, "100.00")
    assert values_match("amount", "100,01", "100.00")
    assert not values_match("amount", "100.02", "100.00")


@pytest.mark.parametrize("raw, expected", [
    ("14.12.2026", "2026-12-14"), ("14.12.26", "2026-12-14"), ("2026-12-14", "2026-12-14"),
    ("14. Dezember 2026", "2026-12-14"), ("December 14, 2026", "2026-12-14"), ("14/12/2026", "2026-12-14"),
    ("14. Dez. 2026", "2026-12-14"), ("20261214", "2026-12-14"), ("31.02.2026", None), ("morgen", None),
])
def test_date_parsing(raw, expected):
    assert parse_date(raw) == expected


@pytest.mark.parametrize("raw, expected", [
    ("14:30 Uhr", "14:30"), ("14.30 Uhr", "14:30"), ("14 Uhr", "14:00"), ("2:30 pm", "14:30"), ("12:00 am", "00:00"),
    ("9", "09:00"), ("später", None),
])
def test_time_parsing(raw, expected):
    assert parse_time(raw) == expected


def test_phone_normalization():
    assert norm_phone("+49 431 556210") == norm_phone("0431 556210") == "0431556210"
    assert norm_phone("(0431) 556 210") == "0431556210"
    assert values_match("phone", "+49 (431) 5562-10", "0431556210")


def test_fuzzy_names_and_addresses():
    assert fuzzy_score("Dr. Anna Schmidt", "Anna Schmidt", names=True) == 1.0
    assert fuzzy_score("Schmidt, Anna", "Anna Schmidt", names=True) >= FUZZY_THRESHOLD
    assert values_match("address", "Lornsenstr. 12, 24105 Kiel", "Lornsenstraße 12, 24105 Kiel")
    assert not values_match("name", "Anna Schulz", "Jonas Petersen")
    assert not values_match("name", "Anna", "Anna Schmidt")  # nur der Vorname reicht nicht


def test_empty_values():
    assert values_match("iban", None, None)
    assert values_match("name", "", None)
    assert not values_match("name", "Anna", None)
    assert normalize_value("ident", " b-2026 12345 ") == "B202612345"
