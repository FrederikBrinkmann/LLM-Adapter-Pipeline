"""Train/Dev/Test-Splits: dedupliziert, gruppiert, geschichtet, mit eingefrorenem Testset.

    python -I evaluation/benchmark/cli.py split

Bedeutung der Splits (die Pipeline wird NICHT feinjustiert/trainiert):
- train: Few-Shot-Beispiele, Arbeit an Prompts und Use-Case-Profilen, Korrekturdaten, Regelentwicklung
- dev:   Entscheidungen (Prompt-Varianten, Schwellen, Modellwahl), beliebig oft messbar
- test:  unberührte Endmessung; nur für Berichte, nie zum Tunen ansehen

Ablauf:
1. Exakte Duplikate (normalisierter Text) entfernen, der erste nach ID bleibt.
2. Fast-Duplikate (Jaccard der Wort-5-Gramme >= NEAR_DUP_JACCARD, Ziffern zu 0) in dieselbe Gruppe legen.
3. Gruppen = Vorlagenfamilie (Generator), Vorlage (syntriq, EasyOctopus), Verkäufer (sinabis), sonst Einzelsatz.
   Eine Gruppe liegt vollständig in einem Split -> Testvorlagen sind im Training ungesehen.
4. Schichtung nach Quelle x Anwendungsfall x Sprache (x Schwierigkeit, wenn die Gruppe einheitlich ist),
   Zielanteile 60/20/20, fester Seed. Ab drei Gruppen bekommt jeder Split mindestens eine.
5. IDs aus vorhandenen Manifesten behalten ihren Split (Testset eingefroren). Ändert sich der Inhalt eines
   Test-Datensatzes (sha256), bricht der Lauf ab, außer mit --refreeze.
"""
from __future__ import annotations

import hashlib
import json
import random
import re
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any, Iterable

from .normalize import strip_invisible
from .schema import COMMITTED_DIR, SPLITS, read_jsonl, write_jsonl

SEED = 20261223
RATIOS = {"train": 0.6, "dev": 0.2, "test": 0.2}
NEAR_DUP_JACCARD = 0.7
SHINGLE = 5
MAX_SHINGLE_DF = 40  # häufige Floskeln ("mit freundlichen grüßen ...") erzeugen keine Kandidaten
MANIFEST_DIR = COMMITTED_DIR / "manifests"


def norm_text(rec: dict[str, Any]) -> str:
    text = " ".join(filter(None, [rec.get("subject"), rec["input_text"], rec.get("attachment_text")]))
    text = strip_invisible(text).lower()
    text = re.sub(r"<[^>]{0,80}>|&nbsp;", " ", text)
    text = re.sub(r"\d", "0", text)
    return " ".join(re.findall(r"\w+", text))


def text_hash(rec: dict[str, Any]) -> str:
    return hashlib.sha256(norm_text(rec).encode("utf-8")).hexdigest()


def record_hash(rec: dict[str, Any]) -> str:
    """Inhaltsprüfsumme eines Datensatzes (ohne Split), für das Manifest."""
    body = {k: v for k, v in rec.items() if k != "split"}
    return hashlib.sha256(json.dumps(body, ensure_ascii=False, sort_keys=True).encode("utf-8")).hexdigest()


def shingles(text: str, n: int = SHINGLE) -> set[int]:
    words = text.split()
    if len(words) < n:
        grams = [" ".join(words)] if words else []
    else:
        grams = [" ".join(words[i:i + n]) for i in range(len(words) - n + 1)]
    return {int(hashlib.blake2b(g.encode(), digest_size=6).hexdigest(), 16) for g in grams}


def jaccard(a: set[int], b: set[int]) -> float:
    return len(a & b) / len(a | b) if a and b else 0.0


class UnionFind:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def find(self, x: str) -> str:
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[max(ra, rb)] = min(ra, rb)


def near_duplicate_pairs(records: list[dict[str, Any]], threshold: float = NEAR_DUP_JACCARD) -> list[tuple[str, str, float]]:
    """Paare mit Jaccard >= threshold. Kandidaten über ein invertiertes Verzeichnis seltener Shingles."""
    sh = {r["id"]: shingles(norm_text(r)) for r in records}
    df: Counter[int] = Counter()
    for s in sh.values():
        df.update(s)
    index: dict[int, list[str]] = defaultdict(list)
    for rid, s in sh.items():
        for h in s:
            if df[h] <= MAX_SHINGLE_DF:
                index[h].append(rid)
    candidates: set[tuple[str, str]] = set()
    for ids in index.values():
        for i in range(len(ids)):
            for j in range(i + 1, len(ids)):
                candidates.add((min(ids[i], ids[j]), max(ids[i], ids[j])))
    pairs = []
    for a, b in candidates:
        score = jaccard(sh[a], sh[b])
        if score >= threshold:
            pairs.append((a, b, score))
    return sorted(pairs)


def dedupe(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[str]]:
    seen: dict[str, str] = {}
    kept, dropped = [], []
    for rec in sorted(records, key=lambda r: r["id"]):
        h = text_hash(rec)
        if h in seen:
            dropped.append(rec["id"])
            continue
        seen[h] = rec["id"]
        kept.append(rec)
    return kept, dropped


def group_key(rec: dict[str, Any]) -> str:
    return rec.get("template_family") or rec["id"]


def stratum(members: list[dict[str, Any]]) -> tuple[str, ...]:
    first = members[0]
    diffs = {m["difficulty"] for m in members}
    langs = {m["language"] for m in members}
    cases = Counter(m["use_case"] for m in members)
    return (first["source"], cases.most_common(1)[0][0], "+".join(sorted(langs)),
            next(iter(diffs)) if len(diffs) == 1 else "gemischt")


def load_manifests(manifest_dir: Path = MANIFEST_DIR) -> dict[str, tuple[str, str]]:
    pinned: dict[str, tuple[str, str]] = {}
    for split in SPLITS:
        path = manifest_dir / f"{split}.json"
        if path.exists():
            data = json.loads(path.read_text(encoding="utf-8"))
            for row in data["records"]:
                pinned[row["id"]] = (split, row["sha256"])
    return pinned


def assign(records: list[dict[str, Any]], pinned: dict[str, tuple[str, str]] | None = None,
           seed: int = SEED, refreeze: bool = False) -> dict[str, str]:
    """Split je Datensatz-ID. Gruppen bleiben zusammen, Schichtung je Stratum, Manifeste haben Vorrang."""
    pinned = pinned or {}
    uf = UnionFind()
    for rec in records:
        uf.union(rec["id"], "G:" + group_key(rec))
    near = near_duplicate_pairs(records)
    for a, b, _ in near:
        uf.union(a, b)
    assign.near_duplicate_pairs = len(near)  # type: ignore[attr-defined]
    groups: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for rec in records:
        groups[uf.find(rec["id"])].append(rec)

    result: dict[str, str] = {}
    free: dict[tuple[str, ...], list[list[dict[str, Any]]]] = defaultdict(list)
    for members in groups.values():
        fixed = {pinned[m["id"]][0] for m in members if m["id"] in pinned}
        changed = [m["id"] for m in members if m["id"] in pinned and pinned[m["id"]][0] == "test"
                   and pinned[m["id"]][1] != record_hash(m)]
        if changed and not refreeze:
            raise ValueError(f"Eingefrorene Test-Datensätze haben sich geändert: {changed[:5]} (Neu einfrieren: --refreeze)")
        if fixed and not refreeze:
            split = "test" if "test" in fixed else sorted(fixed)[0]  # Testzugehörigkeit gewinnt
            for m in members:
                result[m["id"]] = split
            continue
        free[stratum(members)].append(members)

    rng = random.Random(seed)
    for key in sorted(free):
        glist = sorted(free[key], key=lambda g: min(m["id"] for m in g))
        rng.shuffle(glist)
        glist.sort(key=lambda g: -len(g))  # stabil: große Gruppen zuerst, gleich große zufällig
        counts = {s: sum(1 for m in records if result.get(m["id"]) == s and stratum([m])[:3] == key[:3]) for s in SPLITS}
        order = list(glist)
        if len(order) >= 3:
            # jeder Split bekommt mindestens eine Gruppe: die kleinsten an test und dev, der Rest gierig
            for split in ("test", "dev"):
                g = order.pop()
                for m in g:
                    result[m["id"]] = split
                counts[split] += len(g)
        for g in order:
            total = sum(counts.values()) + len(g)
            split = max(SPLITS, key=lambda s: (RATIOS[s] * total - counts[s], -SPLITS.index(s)))
            for m in g:
                result[m["id"]] = split
            counts[split] += len(g)
    return result


def write_manifests(records: list[dict[str, Any]], manifest_dir: Path = MANIFEST_DIR) -> dict[str, str]:
    manifest_dir.mkdir(parents=True, exist_ok=True)
    digests = {}
    for split in SPLITS:
        rows = sorted(({"id": r["id"], "sha256": record_hash(r), "source": r["source"]} for r in records
                       if r["split"] == split), key=lambda x: x["id"])
        overall = hashlib.sha256("\n".join(f"{x['id']} {x['sha256']}" for x in rows).encode()).hexdigest()
        data = {"split": split, "count": len(rows), "sha256_all": overall,
                "note": "IDs + sha256 je Datensatz; Testset eingefroren, siehe evaluation/README.md", "records": rows}
        (manifest_dir / f"{split}.json").write_text(json.dumps(data, ensure_ascii=False, indent=0) + "\n", encoding="utf-8")
        digests[split] = overall
    return digests


def composition(records: Iterable[dict[str, Any]]) -> dict[str, Any]:
    table: dict[str, Counter] = defaultdict(Counter)
    for r in records:
        s = r["split"]
        table["source"][(r["source"], s)] += 1
        table["use_case"][(r["use_case"], s)] += 1
        table["language"][(r["language"], s)] += 1
        table["difficulty"][(r["difficulty"], s)] += 1
        for t in r["tracks"]:
            table["track"][(t, s)] += 1
    return {dim: {f"{k[0]}|{k[1]}": v for k, v in sorted(c.items())} for dim, c in table.items()}


def run_split(processed_dir: Path, splits_dir: Path, refreeze: bool = False, update_manifests: bool = True) -> dict[str, Any]:
    records: list[dict[str, Any]] = []
    for path in sorted(processed_dir.glob("*.jsonl")):
        records.extend(read_jsonl(path))
    kept, dropped = dedupe(records)
    pinned = {} if refreeze else load_manifests()
    mapping = assign(kept, pinned, refreeze=refreeze)
    for rec in kept:
        rec["split"] = mapping[rec["id"]]
    for split in SPLITS:
        write_jsonl(splits_dir / f"{split}.jsonl", (r for r in kept if r["split"] == split))
    digests = write_manifests(kept) if update_manifests else {}
    dropped_by_source = Counter(i.split("-")[0] for i in dropped)
    info = {"total_in": len(records), "exact_duplicates_removed": len(dropped),
            "exact_duplicates_by_source": dict(dropped_by_source),
            "near_duplicate_pairs_grouped": getattr(assign, "near_duplicate_pairs", None), "total": len(kept),
            "per_split": dict(Counter(r["split"] for r in kept)), "manifest_sha256": digests,
            "composition": composition(kept)}
    (splits_dir / "split_info.json").write_text(json.dumps(info, ensure_ascii=False, indent=1), encoding="utf-8")
    return info
