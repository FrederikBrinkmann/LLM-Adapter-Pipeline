"""PII-Baselines auf einem Split laufen lassen und auswerten."""
from __future__ import annotations

import json
import time
from collections import defaultdict
from pathlib import Path
from typing import Any

from .detectors import DETECTORS
from .metrics import aggregate


def run_detectors(records: list[dict[str, Any]], detectors: list[str], out_dir: Path | None = None) -> dict[str, Any]:
    results: dict[str, Any] = {}
    for name in detectors:
        fn = DETECTORS[name]
        preds: dict[str, list[dict]] = {}
        start = time.perf_counter()
        for rec in records:
            preds[rec["id"]] = fn(rec["input_text"])
        elapsed = time.perf_counter() - start
        by_source: dict[str, list] = defaultdict(list)
        for rec in records:
            by_source[rec["source"]].append((rec["pii_spans"], preds[rec["id"]]))
        results[name] = {
            "overall": aggregate((rec["pii_spans"], preds[rec["id"]]) for rec in records),
            "by_source": {s: {**aggregate(rows), "n": len(rows)} for s, rows in sorted(by_source.items())},
            "ms_per_text": round(1000 * elapsed / max(len(records), 1), 2),
        }
        if out_dir:
            out_dir.mkdir(parents=True, exist_ok=True)
            with (out_dir / f"predictions_{name}.jsonl").open("w", encoding="utf-8") as fh:
                for rid, spans in preds.items():
                    fh.write(json.dumps({"id": rid, "spans": spans}, ensure_ascii=False) + "\n")
    return results
