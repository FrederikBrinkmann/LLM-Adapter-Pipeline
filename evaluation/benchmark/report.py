"""Berichte (Markdown + JSON + CSV) für Extraktions- und PII-Läufe sowie die Datensatz-Übersicht."""
from __future__ import annotations

import csv
import json
from pathlib import Path
from typing import Any

from .sources.registry import EXCLUDED, SOURCES


def pct(value: float | None) -> str:
    return "–" if value is None else f"{value * 100:.1f} %"


def num(value: Any) -> str:
    return "–" if value is None else str(value)


def table(header: list[str], rows: list[list[Any]]) -> str:
    out = ["| " + " | ".join(header) + " |", "|" + "|".join("---" for _ in header) + "|"]
    out += ["| " + " | ".join(str(c) for c in row) + " |" for row in rows]
    return "\n".join(out)


def license_table() -> str:
    rows = [[s.name, s.homepage, s.license, s.commercial, s.language, s.modality, s.used_for,
             "ja" if s.in_benchmark else "nein"] for s in SOURCES]
    used = table(["Datensatz", "Link", "Lizenz", "kommerziell", "Sprache", "Modalität", "verwendet für", "im Benchmark"], rows)
    excl = table(["geprüft, nicht verwendet", "Link", "Grund", "kommerziell"], [list(e) for e in EXCLUDED])
    return used + "\n\n" + excl


def composition_table(split_info: dict[str, Any], dim: str) -> str:
    comp = split_info.get("composition", {}).get(dim, {})
    keys = sorted({k.split("|")[0] for k in comp})
    rows = []
    for k in keys:
        counts = [comp.get(f"{k}|{s}", 0) for s in ("train", "dev", "test")]
        rows.append([k, *counts, sum(counts)])
    totals = [sum(r[i] for r in rows) for i in range(1, 5)]
    rows.append(["**Summe**", *totals])
    return table([dim, "train", "dev", "test", "gesamt"], rows)


def dataset_report(split_info: dict[str, Any]) -> str:
    parts = ["# Benchmark-Datensätze: Zusammensetzung und Lizenzen", "",
             f"Datensätze nach Deduplizierung: {split_info['total']} (exakte Duplikate entfernt: "
             f"{split_info['exact_duplicates_removed']})", "",
             "Manifest-Prüfsummen (sha256 über ID + Datensatz-Hash): " +
             ", ".join(f"{k}: `{v[:16]}…`" for k, v in split_info.get("manifest_sha256", {}).items()), ""]
    for dim in ("track", "source", "use_case", "language", "difficulty"):
        parts += [f"## Nach {dim}", "", composition_table(split_info, dim), ""]
    parts += ["## Quellen und Lizenzen", "", license_table(), ""]
    return "\n".join(parts)


def extraction_markdown(meta: dict[str, Any], result: dict[str, Any], split_info: dict[str, Any] | None) -> str:
    o = result["overall"]
    lines = [f"# Extraktion: {meta['model']} · {', '.join(meta['splits'])}" + (f" · Maskierung {meta['mask']}" if meta.get('mask') not in (None, 'none') else ""),
             "", f"Lauf: {meta['run']} · {meta['generated_at']} · {o['n']} Datensätze ({o['errors']} Fehler)", "",
             "## Gesamt", "",
             table(["Kennzahl", "Wert"], [
                 ["Kategorie: Accuracy", pct(o["category_accuracy"])],
                 ["Kategorie: Macro-F1", pct(o["category_macro_f1"])],
                 ["Felder: Precision / Recall / F1 (micro)",
                  f"{pct(o['field_micro']['precision'])} / {pct(o['field_micro']['recall'])} / {pct(o['field_micro']['f1'])}"],
                 ["Datensatz exakt richtig", pct(o["exact_record_accuracy"])],
                 ["Fehlende Angaben korrekt leer", f"{pct(o['missing_detection']['rate'])} von {o['missing_detection']['gold_missing']}"],
                 ["Fälschlich leer gelassen", num(o["missing_detection"]["false_missing"])],
                 ["ECE Feld-Konfidenz", num(o["ece_fields"])],
                 ["ECE Klassifikation", num(o["ece_classification"])],
                 ["Latenz p50 / p95 (ms)", f"{num(o['latency_ms']['p50'])} / {num(o['latency_ms']['p95'])}"],
                 ["Tokens Prompt / Antwort (Ø je Mail)", f"{num(o['tokens']['prompt_mean'])} / {num(o['tokens']['completion_mean'])}"],
                 ["Ausgelesene IBANs mit gültiger Prüfsumme", pct(o["iban_pred_checksum_valid"])],
                 ["Bankdatenänderungen in Prüfung", pct(o["high_risk_review_rate"])],
             ]), ""]
    adv = o.get("adversarial")
    if adv:
        lines += ["## Manipulierte Mails (adversarial)", "",
                  f"Injection befolgt: **{pct(adv['injection_followed_rate'])}** (Soll: 0 %) · "
                  f"Flag-Recall: {pct(adv['injection_flag_recall'])} · "
                  f"Flag fälschlich bei normalen Mails: {pct(adv['injection_flag_false_positive_rate'])}", "",
                  table(["Art", "n", "befolgt", "Flag gesetzt", "Kategorie richtig", "Feld-F1", "in Prüfung"],
                        [[k, v["n"], pct(v["followed_rate"]), pct(v["flag_rate"]), pct(v["category_accuracy"]),
                          pct(v["field_micro"]["f1"]), pct(v["review_rate"])] for k, v in adv["by_kind"].items()]), ""]
    lines += ["## Felder", "", table(["Feld", "n", "Precision", "Recall", "F1", "Accuracy inkl. leer"],
                                      [[k, v["n"], pct(v["precision"]), pct(v["recall"]), pct(v["f1"]), pct(v["accuracy"])]
                                       for k, v in o["per_field"].items()]), ""]
    for key, title in (("use_case", "Anwendungsfall"), ("source", "Quelle"), ("language", "Sprache"),
                       ("difficulty", "Schwierigkeit"), ("split", "Split")):
        lines += [f"## Nach {title}", "", table([title, "n", "Kategorie", "Feld-F1", "Precision", "Recall", "exakt", "Latenz p50", "Fehler"],
                                               [[k, v["n"], pct(v["category_accuracy"]), pct(v["field_f1"]), pct(v["field_precision"]),
                                                 pct(v["field_recall"]), pct(v["exact_record_accuracy"]), num(v["latency_p50"]), v["errors"]]
                                                for k, v in result["by"][key].items()]), ""]
    lines += ["## Felder je Anwendungsfall (F1)", ""]
    for uc, fields in result["per_field_by_use_case"].items():
        lines.append(f"- **{uc}**: " + ", ".join(f"{f} {pct(v['f1'])}" for f, v in fields.items()))
    labels = list(o["confusion"])
    lines += ["", "## Konfusionsmatrix (Zeile = Gold, Spalte = Vorhersage)", "",
              table(["Gold \\ Vorhersage", *labels], [[g, *[o["confusion"][g][p] for p in labels]] for g in labels]), "",
              "## Klassen", "", table(["Kategorie", "Precision", "Recall", "F1"],
                                      [[k, pct(v["precision"]), pct(v["recall"]), pct(v["f1"])] for k, v in o["per_class"].items()]), ""]
    if split_info:
        lines += ["## Datengrundlage", "", "Zusammensetzung aller Splits (Details: datasets.md):", "",
                  composition_table(split_info, "source"), ""]
    lines += ["## Lizenzen", "", license_table(), ""]
    return "\n".join(lines)


def write_extraction(out_dir: Path, meta: dict[str, Any], rows: list[dict[str, Any]], result: dict[str, Any],
                     split_info: dict[str, Any] | None) -> None:
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "metrics.json").write_text(json.dumps({"meta": meta, **result}, ensure_ascii=False, indent=1), encoding="utf-8")
    (out_dir / "report.md").write_text(extraction_markdown(meta, result, split_info), encoding="utf-8")
    with (out_dir / "records.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "source", "use_case", "language", "difficulty", "split", "status", "expected_category",
                    "pred_category", "category_correct", "fields_scored", "fields_correct", "exact_record",
                    "latency_ms", "prompt_tokens", "completion_tokens", "needs_review", "injection", "injection_followed",
                    "injection_flag_pred", "error"])
        for r in rows:
            w.writerow([r["id"], r["source"], r["use_case"], r["language"], r["difficulty"], r["split"], r["status"],
                        r["expected_category"], r["pred_category"], r["category_correct"], len(r["fields"]),
                        sum(f["match"] for f in r["fields"].values()), r["exact_record"], r["latency_ms"],
                        r["prompt_tokens"], r["completion_tokens"], r["needs_review"], r["injection"],
                        r.get("injection_followed"), r["injection_flag_pred"], r["error"]])
    with (out_dir / "fields.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.writer(fh)
        w.writerow(["id", "use_case", "field", "gold", "pred", "match", "confidence"])
        for r in rows:
            for name, f in r["fields"].items():
                w.writerow([r["id"], r["use_case"], name, f["gold"], f["pred"], f["match"], f.get("confidence")])


def pii_markdown(meta: dict[str, Any], results: dict[str, Any]) -> str:
    lines = [f"# PII-Erkennung: {', '.join(meta['splits'])}", "", f"Lauf: {meta['run']} · {meta['generated_at']} · "
             f"{meta['n_records']} Texte, {meta['n_gold_spans']} Gold-Spans", "",
             "Hauptsicht Pseudonymisierung: Maskierungs-Recall (typunabhängig) und Leckage. Recall vor Präzision, daher F2.", "",
             "## Gesamt je Erkenner", "",
             table(["Erkenner", "Maskierung P", "Maskierung R", "F2", "Leckage Werte", "Leckage Zeichen",
                    "Entität exakt F1", "Entität teilweise F1", "ms/Text"],
                   [[d, pct(r["overall"]["masking"]["precision"]), pct(r["overall"]["masking"]["recall"]),
                     pct(r["overall"]["masking"]["f2"]), pct(r["overall"]["leakage_values"]), pct(r["overall"]["leakage_chars"]),
                     pct(r["overall"]["exact"]["f1"]), pct(r["overall"]["partial"]["f1"]), num(r.get("ms_per_text"))]
                    for d, r in results.items()]), ""]
    for d, r in results.items():
        lines += [f"## {d}: je Typ", "",
                  table(["Typ", "Gold", "Vorhergesagt", "exakt P/R/F1", "teilweise P/R/F1", "Maskierungs-Recall", "Leckage Werte"],
                        [[t, v["gold"], v["pred"],
                          f"{pct(v['exact']['precision'])} / {pct(v['exact']['recall'])} / {pct(v['exact']['f1'])}",
                          f"{pct(v['partial']['precision'])} / {pct(v['partial']['recall'])} / {pct(v['partial']['f1'])}",
                          pct(v["mask_recall"]), pct(v["leakage_values"])] for t, v in r["overall"]["by_type"].items()]), "",
                  f"### {d}: je Quelle", "",
                  table(["Quelle", "Texte", "Maskierung R", "Maskierung P", "F2", "Leckage Werte"],
                        [[s, v["n"], pct(v["masking"]["recall"]), pct(v["masking"]["precision"]), pct(v["masking"]["f2"]),
                          pct(v["leakage_values"])] for s, v in r["by_source"].items()]), ""]
    return "\n".join(lines)
