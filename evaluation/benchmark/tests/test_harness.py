"""Ende-zu-Ende mit dem Mock-Modell: Datensätze -> Produktionspipeline -> Vorhersagen -> Metriken."""
import asyncio
import os
import tempfile
from pathlib import Path

import pytest

pytest.importorskip("faker")
os.environ.setdefault("LLM_PIPELINE_DATABASE_URL", f"sqlite:///{Path(tempfile.mkdtemp()) / 'eval.db'}")
os.environ.setdefault("LLM_PIPELINE_LLM_MODEL_IDS", '["mock"]')
os.environ.setdefault("LLM_PIPELINE_LLM_DEFAULT_MODEL", "mock")

from evaluation.benchmark import harness  # noqa: E402
from evaluation.benchmark.generator.generate import generate  # noqa: E402
from evaluation.benchmark.scoring import score_all  # noqa: E402


@pytest.fixture(scope="module")
def records():
    recs = generate(per_template=1, adversarial_per_kind=1)
    for r in recs:
        r["split"] = "dev"
    return recs[:12] + [r for r in recs if r["difficulty"] == "adversarial"][:3]


def test_profile_is_valid_production_config():
    from evaluation.benchmark.profile import eval_profile

    config = eval_profile()
    assert config.fallback_category == "sonstiges"
    assert "injection_suspected" in {f.name for f in config.fields_for("eingangsrechnung")}
    assert config.category("bankdaten_aenderung").always_review


@pytest.mark.parametrize("mask", [None, "regex", "gold"])
def test_mock_run_end_to_end(records, tmp_path, mask):
    harness.setup_models(["mock"])
    preds = asyncio.run(harness.run(records, "mock", tmp_path / "pred.jsonl", mask=mask, progress=False))
    assert len(preds) == len(records)
    assert all(p["status"] == "success" for p in preds), [p.get("error") for p in preds]
    rows, result = score_all(records, {p["id"]: p for p in preds})
    o = result["overall"]
    assert o["n"] == len(records) and o["errors"] == 0
    assert 0 <= o["field_micro"]["f1"] <= 1
    assert o["adversarial"]["n"] == 3
    # fortsetzbar: zweiter Lauf erzeugt keine neuen Zeilen
    again = asyncio.run(harness.run(records, "mock", tmp_path / "pred.jsonl", mask=mask, progress=False))
    assert len((tmp_path / "pred.jsonl").read_text().splitlines()) == len(records) == len(again)


def test_masked_text_hides_pii(records):
    from evaluation.benchmark.pii.masking import pseudonymize

    for rec in records:
        masked, mapping = pseudonymize(rec["input_text"], rec["pii_spans"])
        assert set(mapping.values()) == {s["value"] for s in rec["pii_spans"]}
        for span in rec["pii_spans"]:
            assert span["value"] not in masked, (rec["id"], span)  # kein ungelabelter Rest im Text


def test_stratified_sample_keeps_strata(records):
    sample = harness.stratified_sample(records, 5)
    assert {r["difficulty"] for r in sample} >= {"adversarial"}
    assert len({(r["use_case"], r["difficulty"]) for r in sample}) >= 3
