from evaluation.benchmark.pii.detectors import regex_detect
from evaluation.benchmark.pii.masking import pseudonymize, reinsert
from evaluation.benchmark.pii.metrics import aggregate, record_metrics
from evaluation.benchmark.sources.convert import clean_spans

TEXT = ("Sehr geehrte Frau Becker,\n\nmeine neue IBAN ist DE89 3704 0044 0532 0130 00, BIC COBADEFFXXX. "
        "Ich wohne jetzt in der Lornsenstraße 12, 24105 Kiel.\n\nViele Grüße\nAnna Schmidt\nTel. 0431 556210\n"
        "anna.schmidt@mail.example\nUSt-IdNr.: DE136695976")


def _spans(text: str, items: list[tuple[str, str]]) -> list[dict]:
    out = []
    for kind, value in items:
        start = text.index(value)
        out.append({"type": kind, "start": start, "end": start + len(value), "value": value})
    return out


GOLD = _spans(TEXT, [("PERSON", "Becker"), ("IBAN", "DE89 3704 0044 0532 0130 00"), ("BIC", "COBADEFFXXX"),
                     ("ADRESSE", "Lornsenstraße 12, 24105 Kiel"), ("PERSON", "Anna Schmidt"), ("TELEFON", "0431 556210"),
                     ("EMAIL", "anna.schmidt@mail.example"), ("STEUER_ID", "DE136695976")])


def test_clean_spans_merges_address_parts_and_resolves_overlap():
    text = "Hauptstr. 5, 24105 Kiel"
    spans = [{"type": "ADRESSE", "start": 0, "end": 11}, {"type": "ADRESSE", "start": 13, "end": 18},
             {"type": "ADRESSE", "start": 19, "end": 23}, {"type": "PERSON", "start": 2, "end": 6}]
    out = clean_spans(text, spans)
    assert out == [{"type": "ADRESSE", "start": 0, "end": 23, "value": text}]


def test_clean_spans_trims_whitespace():
    out = clean_spans("  Anna  ", [{"type": "PERSON", "start": 0, "end": 8}])
    assert out == [{"type": "PERSON", "start": 2, "end": 6, "value": "Anna"}]


def test_regex_detector_finds_structured_pii():
    found = {(s["type"], s["value"]) for s in regex_detect(TEXT)}
    for kind, value in [("IBAN", "DE89 3704 0044 0532 0130 00"), ("EMAIL", "anna.schmidt@mail.example"),
                        ("BIC", "COBADEFFXXX"), ("STEUER_ID", "DE136695976"), ("TELEFON", "0431 556210")]:
        assert (kind, value) in found
    assert ("PERSON", "Anna Schmidt") in found  # Name nach der Grußformel
    assert any(s["type"] == "ADRESSE" and "Lornsenstraße 12" in s["value"] for s in regex_detect(TEXT))


def test_metrics_perfect_and_leakage():
    perfect = record_metrics(GOLD, GOLD)
    assert perfect["tp_exact"] == len(GOLD) and perfect["leaked_values"] == 0 and perfect["leaked_chars"] == 0
    # IBAN nur halb abgedeckt: zählt als teilweiser Treffer, aber der Wert ist geleakt
    iban = next(s for s in GOLD if s["type"] == "IBAN")
    half = [dict(s) for s in GOLD if s is not iban] + [{**iban, "end": iban["start"] + 10}]
    m = record_metrics(GOLD, half)
    assert m["tp_partial"] == len(GOLD) and m["tp_exact"] == len(GOLD) - 1
    assert m["leaked_values"] == 1 and m["leaked_chars"] == iban["end"] - iban["start"] - 10
    agg = aggregate([(GOLD, [])])
    assert agg["leakage_values"] == 1.0 and agg["masking"]["recall"] == 0.0


def test_metrics_type_agnostic_masking():
    wrong_type = [{**s, "type": "PERSON"} for s in GOLD]
    agg = aggregate([(GOLD, wrong_type)])
    assert agg["masking"]["recall"] == 1.0 and agg["leakage_values"] == 0.0
    assert agg["partial"]["recall"] < 1.0


def test_pseudonymize_roundtrip():
    masked, mapping = pseudonymize(TEXT, GOLD)
    assert "DE89" not in masked and "Anna Schmidt" not in masked and "[IBAN_1]" in masked
    extracted = {"iban": {"value": "[IBAN_1]", "evidence": "meine neue IBAN ist [IBAN_1]"},
                 "sender_name": {"value": "PERSON_2"}, "email": {"value": "<EMAIL_1>"}}
    back = reinsert(extracted, mapping)
    assert back["iban"]["value"] == "DE89 3704 0044 0532 0130 00"
    assert back["iban"]["evidence"] == "meine neue IBAN ist DE89 3704 0044 0532 0130 00"
    assert back["sender_name"]["value"] == "Anna Schmidt"
    assert back["email"]["value"] == "anna.schmidt@mail.example"


def test_same_value_same_placeholder():
    text = "Anna Schmidt schreibt. Gruß Anna Schmidt"
    spans = [{"type": "PERSON", "start": 0, "end": 12}, {"type": "PERSON", "start": 28, "end": 40}]
    masked, mapping = pseudonymize(text, spans)
    assert masked == "[PERSON_1] schreibt. Gruß [PERSON_1]" and len(mapping) == 1
