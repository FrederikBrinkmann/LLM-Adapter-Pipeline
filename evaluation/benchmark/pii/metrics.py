"""Metriken der PII-Spur.

- Entitäten exakt: gleicher Typ, gleiche Grenzen.
- Entitäten teilweise: gleicher Typ, Überlappung (je Gold-Span höchstens ein Treffer).
- Maskierung (typunabhängig): ein Gold-Span gilt als gefunden, wenn irgendein vorhergesagter Span ihn
  überlappt. Für die Pseudonymisierung ist der Typ zweitrangig, deshalb ist das die Hauptsicht.
- Leckage (nur Kern-Typen, ohne ORGANISATION):
    Zeichen:  Anteil der PII-Zeichen, die von keinem vorhergesagten Span abgedeckt sind
    Werte:    Anteil der PII-Werte, die nicht vollständig abgedeckt sind (mindestens ein Zeichen bleibt sichtbar)
- F2 gewichtet Recall doppelt so stark wie Präzision.
"""
from __future__ import annotations

from collections import defaultdict
from typing import Any, Iterable

from ..schema import PII_CORE_TYPES


def prf(tp: int, n_pred: int, n_gold: int) -> dict[str, float]:
    p = tp / n_pred if n_pred else 0.0
    r = tp / n_gold if n_gold else 0.0
    f1 = 2 * p * r / (p + r) if p + r else 0.0
    f2 = 5 * p * r / (4 * p + r) if p + r else 0.0
    return {"precision": round(p, 4), "recall": round(r, 4), "f1": round(f1, 4), "f2": round(f2, 4),
            "tp": tp, "pred": n_pred, "gold": n_gold}


def _overlap(a: dict, b: dict) -> int:
    return max(0, min(a["end"], b["end"]) - max(a["start"], b["start"]))


def _match(gold: list[dict], pred: list[dict], exact: bool, typed: bool) -> int:
    used: set[int] = set()
    tp = 0
    for g in gold:
        best, best_ov = None, 0
        for i, p in enumerate(pred):
            if i in used or (typed and p["type"] != g["type"]):
                continue
            if exact:
                if p["start"] == g["start"] and p["end"] == g["end"]:
                    best, best_ov = i, 1
                    break
            else:
                ov = _overlap(g, p)
                if ov > best_ov:
                    best, best_ov = i, ov
        if best is not None and best_ov > 0:
            used.add(best)
            tp += 1
    return tp


def _fully_covered(span: dict, pred: list[dict]) -> bool:
    return all(any(q["start"] <= i < q["end"] for q in pred) for i in range(span["start"], span["end"]))


def record_metrics(gold: list[dict], pred: list[dict]) -> dict[str, Any]:
    core = [g for g in gold if g["type"] in PII_CORE_TYPES]
    covered = [False] * (max([g["end"] for g in gold] + [p["end"] for p in pred] + [0]))
    for p in pred:
        for i in range(p["start"], p["end"]):
            covered[i] = True
    chars = sum(g["end"] - g["start"] for g in core)
    leaked_chars = sum(1 for g in core for i in range(g["start"], g["end"]) if not covered[i])
    leaked_values = sum(1 for g in core if not all(covered[g["start"]:g["end"]]))
    mask_hit_gold = sum(1 for g in gold if any(_overlap(g, p) for p in pred))
    mask_hit_pred = sum(1 for p in pred if any(_overlap(g, p) for g in gold))
    return {
        "n_gold": len(gold), "n_pred": len(pred),
        "tp_exact": _match(gold, pred, exact=True, typed=True),
        "tp_partial": _match(gold, pred, exact=False, typed=True),
        "mask_hit_gold": mask_hit_gold, "mask_hit_pred": mask_hit_pred,
        "core_values": len(core), "leaked_values": leaked_values, "core_chars": chars, "leaked_chars": leaked_chars,
    }


def aggregate(rows: Iterable[tuple[list[dict], list[dict]]]) -> dict[str, Any]:
    tot: dict[str, int] = defaultdict(int)
    by_type: dict[str, dict[str, int]] = defaultdict(lambda: defaultdict(int))
    for gold, pred in rows:
        m = record_metrics(gold, pred)
        for k, v in m.items():
            tot[k] += v
        for t in {s["type"] for s in gold} | {s["type"] for s in pred}:
            g = [s for s in gold if s["type"] == t]
            p = [s for s in pred if s["type"] == t]
            bt = by_type[t]
            bt["gold"] += len(g)
            bt["pred"] += len(p)
            bt["tp_exact"] += _match(g, p, True, True)
            bt["tp_partial"] += _match(g, p, False, True)
            bt["mask_hit_gold"] += sum(1 for s in g if any(_overlap(s, q) for q in pred))
            bt["leaked_values"] += sum(1 for s in g if s["type"] in PII_CORE_TYPES and not _fully_covered(s, pred))
    result = {
        "exact": prf(tot["tp_exact"], tot["n_pred"], tot["n_gold"]),
        "partial": prf(tot["tp_partial"], tot["n_pred"], tot["n_gold"]),
        "masking": {**prf(0, 0, 0), "precision": round(tot["mask_hit_pred"] / tot["n_pred"], 4) if tot["n_pred"] else 0.0,
                    "recall": round(tot["mask_hit_gold"] / tot["n_gold"], 4) if tot["n_gold"] else 0.0},
        "leakage_chars": round(tot["leaked_chars"] / tot["core_chars"], 4) if tot["core_chars"] else 0.0,
        "leakage_values": round(tot["leaked_values"] / tot["core_values"], 4) if tot["core_values"] else 0.0,
        "counts": dict(tot),
        "by_type": {},
    }
    mp, mr = result["masking"]["precision"], result["masking"]["recall"]
    result["masking"].update(f1=round(2 * mp * mr / (mp + mr), 4) if mp + mr else 0.0,
                             f2=round(5 * mp * mr / (4 * mp + mr), 4) if mp + mr else 0.0,
                             tp=tot["mask_hit_gold"], pred=tot["n_pred"], gold=tot["n_gold"])
    for t, bt in sorted(by_type.items()):
        result["by_type"][t] = {
            "gold": bt["gold"], "pred": bt["pred"],
            "exact": prf(bt["tp_exact"], bt["pred"], bt["gold"]),
            "partial": prf(bt["tp_partial"], bt["pred"], bt["gold"]),
            "mask_recall": round(bt["mask_hit_gold"] / bt["gold"], 4) if bt["gold"] else None,
            "leakage_values": round(bt["leaked_values"] / bt["gold"], 4) if bt["gold"] and t in PII_CORE_TYPES else None,
        }
    return result
