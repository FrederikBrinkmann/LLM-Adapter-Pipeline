import json
from collections import Counter, defaultdict

import pytest

pytest.importorskip("faker")

from evaluation.benchmark import split as split_mod  # noqa: E402
from evaluation.benchmark.generator.generate import generate  # noqa: E402
from evaluation.benchmark.schema import COMMITTED_DIR, data_dir, read_jsonl  # noqa: E402


def _word(i: int, k: int) -> str:
    """Wort ohne Ziffern (Ziffern werden beim Deduplizieren zu 0 normalisiert)."""
    n, out = i * 97 + k * 13 + 7, ""
    while n:
        n, r = divmod(n, 26)
        out += chr(97 + r)
    return out + "x" * k


def _public_like(n: int = 200) -> list[dict]:
    """Einzelsätze ohne Vorlagenfamilie, zwei Strata; plus ein exaktes und ein Fast-Duplikat."""
    recs = []
    for i in range(n):
        uc = "reklamation" if i % 2 else "kuendigung"
        recs.append({"id": f"pub-{i:04d}", "source": "pub", "license": "x", "use_case": uc, "language": "de",
                     "difficulty": "medium", "tracks": ["extraction"],
                     "input_text": f"Text über {uc} mit eigenem Inhalt " + " ".join(_word(i, k) for k in range(12))})
    recs.append({**recs[0], "id": "pub-dup-exact"})
    recs.append({**recs[1], "id": "pub-dup-near", "input_text": recs[1]["input_text"] + " ergänzt"})
    return recs


@pytest.fixture(scope="module")
def assigned():
    records = generate(per_template=10, adversarial_per_kind=4) + _public_like()
    kept, dropped = split_mod.dedupe(records)
    mapping = split_mod.assign(kept, {})
    for r in kept:
        r["split"] = mapping[r["id"]]
    return kept, dropped


def test_exact_duplicates_removed(assigned):
    kept, dropped = assigned
    assert "pub-dup-exact" in dropped
    hashes = Counter(split_mod.text_hash(r) for r in kept)
    assert max(hashes.values()) == 1


def test_template_families_do_not_cross_splits(assigned):
    kept, _ = assigned
    fam = defaultdict(set)
    for r in kept:
        if r.get("template_family"):
            fam[r["template_family"]].add(r["split"])
    assert all(len(s) == 1 for s in fam.values())


def test_near_duplicates_same_split(assigned):
    kept, _ = assigned
    by_id = {r["id"]: r for r in kept}
    assert by_id["pub-dup-near"]["split"] == by_id["pub-0001"]["split"]
    for a, b, _ in split_mod.near_duplicate_pairs(kept):
        assert by_id[a]["split"] == by_id[b]["split"]


def test_every_use_case_and_language_has_unseen_test_templates(assigned):
    kept, _ = assigned
    synth = [r for r in kept if r["source"] == "synthetic_de"]
    cells = {(r["use_case"], r["language"]) for r in synth}
    for uc, lang in cells:
        splits = {r["split"] for r in synth if r["use_case"] == uc and r["language"] == lang}
        assert splits == {"train", "dev", "test"}, (uc, lang)


def test_stratified_proportions_for_single_records(assigned):
    kept, _ = assigned
    pub = [r for r in kept if r["source"] == "pub"]
    for uc in ("reklamation", "kuendigung"):
        c = Counter(r["split"] for r in pub if r["use_case"] == uc)
        total = sum(c.values())
        for s, target in split_mod.RATIOS.items():
            assert abs(c[s] / total - target) <= 0.03, (uc, s, c)


def test_difficulties_spread_over_splits(assigned):
    kept, _ = assigned
    synth = [r for r in kept if r["source"] == "synthetic_de" and r["difficulty"] != "adversarial"]
    for diff in ("easy", "medium", "hard"):
        c = Counter(r["split"] for r in synth if r["difficulty"] == diff)
        total = sum(c.values())
        assert 0.45 <= c["train"] / total <= 0.75 and c["test"] / total >= 0.1, (diff, c)


def test_frozen_test_set_detects_changes(assigned):
    kept, _ = assigned
    pinned = {r["id"]: (r["split"], split_mod.record_hash(r)) for r in kept}
    again = split_mod.assign(kept, pinned)
    assert all(again[r["id"]] == r["split"] for r in kept)
    victim = next(r for r in kept if r["split"] == "test")
    changed = [dict(r, input_text=r["input_text"] + " geändert") if r["id"] == victim["id"] else r for r in kept]
    with pytest.raises(ValueError, match="eingefroren|geändert"):
        split_mod.assign(changed, pinned)


def test_committed_manifests_match_local_splits():
    """Wenn die vollen Daten lokal liegen: Manifest-IDs und Hashes stimmen mit den Splits überein."""
    splits_dir = data_dir() / "splits"
    manifest = COMMITTED_DIR / "manifests" / "test.json"
    if not (splits_dir / "test.jsonl").exists() or not manifest.exists():
        pytest.skip("volle Daten nicht vorhanden")
    data = json.loads(manifest.read_text(encoding="utf-8"))
    local = {r["id"]: split_mod.record_hash(r) for r in read_jsonl(splits_dir / "test.jsonl")}
    assert {row["id"]: row["sha256"] for row in data["records"]} == local
    # keine ID in zwei Splits
    seen = Counter()
    for s in ("train", "dev", "test"):
        seen.update(r["id"] for r in json.loads((COMMITTED_DIR / "manifests" / f"{s}.json").read_text())["records"])
    assert max(seen.values()) == 1
