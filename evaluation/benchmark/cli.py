"""Kommandozeile für den Benchmark.

Aufruf (Daten sind fremd -> Python isoliert, Skript liegt außerhalb des Datenordners):
    python -I evaluation/benchmark/cli.py <befehl> [...]
oder im Repo-Wurzelverzeichnis:
    python -m evaluation.benchmark.cli <befehl> [...]

Befehle:
    download   öffentliche Datensätze laden (gepinnte URLs, sha256-Prüfung)
    convert    Rohdaten -> einheitliches JSONL (processed/)
    generate   synthetische deutsche Mails erzeugen (processed/synthetic_de.jsonl)
    split      deduplizieren, Splits bilden, Manifeste schreiben (Testset eingefroren)
    prepare    download + convert + generate + split
    sample     kleine Stichprobe der synthetischen Daten ins Repo schreiben
    run        Extraktion über die Pipeline (Modell wählbar), Bericht schreiben
    score      Bericht aus vorhandenen Vorhersagen neu berechnen
    pii        PII-Baselines (regex, ner, combo) auswerten
    datasets   Datensatz-Übersicht (Zusammensetzung + Lizenzen) als Markdown
Datenordner: $INBOUND_EVAL_DATA oder ~/data/inbound-eval (Rohdaten, processed, splits, runs).
"""
from __future__ import annotations

import sys
from pathlib import Path

if __package__ in (None, ""):  # Aufruf als Skript (python -I .../cli.py): Repo-Wurzel in den Pfad
    sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
    __package__ = "evaluation.benchmark"

import argparse  # noqa: E402
import asyncio  # noqa: E402
import json  # noqa: E402
import os  # noqa: E402
from datetime import datetime  # noqa: E402

from evaluation.benchmark.schema import (  # noqa: E402
    COMMITTED_DIR,
    SPLITS,
    data_dir,
    read_jsonl,
    write_jsonl,
)


def _paths(args: argparse.Namespace) -> dict[str, Path]:
    base = data_dir(getattr(args, "data_dir", None))
    return {"base": base, "raw": base / "raw", "processed": base / "processed", "splits": base / "splits",
            "runs": base / "runs"}


def _split_info(p: dict[str, Path]) -> dict | None:
    path = p["splits"] / "split_info.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def cmd_download(args, p) -> None:
    from evaluation.benchmark.sources.download import download

    for k, v in download(p["raw"], args.only, args.force).items():
        print(f"  {k}: {v}")


def cmd_convert(args, p) -> None:
    from evaluation.benchmark.sources.convert import convert_all

    for k, v in convert_all(p["raw"], p["processed"], args.only).items():
        print(f"  {k}: {v} Datensätze")


def cmd_generate(args, p) -> None:
    from evaluation.benchmark.generator.generate import generate

    records = generate(args.seed, args.per_template, args.adversarial_per_kind)
    n = write_jsonl(p["processed"] / "synthetic_de.jsonl", records)
    print(f"  synthetic_de: {n} Datensätze")


def cmd_split(args, p) -> None:
    from evaluation.benchmark.split import run_split

    info = run_split(p["processed"], p["splits"], refreeze=args.refreeze)
    print(f"  {info['total']} Datensätze, Duplikate entfernt: {info['exact_duplicates_removed']}, je Split: {info['per_split']}")
    print(f"  Manifeste: {COMMITTED_DIR / 'manifests'}")


def cmd_sample(args, p) -> None:
    from evaluation.benchmark.harness import stratified_sample

    recs = [r for r in read_jsonl(p["processed"] / "synthetic_de.jsonl")]
    sample = stratified_sample(recs, args.n, keep_adversarial=False)
    adv = [r for r in recs if r["difficulty"] == "adversarial"]
    seen, extra = set(), []
    for r in adv:  # je Manipulationsart ein Beispiel
        if r["adversarial"]["kind"] not in seen:
            seen.add(r["adversarial"]["kind"])
            extra.append(r)
    n = write_jsonl(COMMITTED_DIR / "sample_synthetic_de.jsonl", sample + extra)
    print(f"  {n} Beispiele -> {COMMITTED_DIR / 'sample_synthetic_de.jsonl'}")


def cmd_datasets(args, p) -> None:
    from evaluation.benchmark.report import dataset_report

    info = _split_info(p)
    if not info:
        raise SystemExit("Erst 'split' ausführen")
    out = Path(args.out) if args.out else COMMITTED_DIR / "datasets.md"
    out.write_text(dataset_report(info), encoding="utf-8")
    print(f"  {out}")


def _score_and_report(records, preds, meta, out_dir, p) -> dict:
    from evaluation.benchmark.report import write_extraction
    from evaluation.benchmark.scoring import score_all

    rows, result = score_all(records, preds)
    write_extraction(out_dir, meta, rows, result, _split_info(p))
    return result


def cmd_run(args, p) -> None:
    from evaluation.benchmark import harness

    if not os.environ.get("LLM_PIPELINE_DATABASE_URL"):
        os.environ["LLM_PIPELINE_DATABASE_URL"] = f"sqlite:///{p['base'] / 'eval.db'}"  # wird nicht benutzt, nur gesetzt
    records = harness.load_records(p["splits"], args.split, "extraction", args.source)
    if args.use_case:
        records = [r for r in records if r["use_case"] in args.use_case]
    if args.difficulty:
        records = [r for r in records if r["difficulty"] in args.difficulty]
    if args.ids:  # feste ID-Liste (z. B. ids.txt eines anderen Laufs) für Vergleiche auf identischen Mails
        wanted = set(Path(args.ids).read_text(encoding="utf-8").split())
        records = [r for r in records if r["id"] in wanted]
    else:
        records = harness.stratified_sample(records, args.sample, keep_adversarial=not args.no_adversarial)
    if args.limit:
        records = records[: args.limit]
    run_name = args.run_name or f"{datetime.now():%Y%m%d-%H%M}_{args.model}_{'-'.join(args.split)}" + (
        f"_mask-{args.mask}" if args.mask != "none" else "")
    out_dir = p["runs"] / run_name
    print(f"Extraktion: {len(records)} Datensätze · Modell {args.model} · Maskierung {args.mask} -> {out_dir}")
    harness.setup_models([args.model])
    preds_list = asyncio.run(harness.run(records, args.model, out_dir / "predictions.jsonl", args.mask,
                                         args.concurrency, not args.no_injection_field))
    preds = {pr["id"]: pr for pr in preds_list}
    meta = {"run": run_name, "model": args.model, "splits": args.split, "mask": args.mask, "n": len(records),
            "sample": args.sample, "generated_at": datetime.now().isoformat(timespec="seconds"),
            "injection_field": not args.no_injection_field,
            "endpoint": os.environ.get("EVAL_OPENAI_BASE_URL") if args.model != "mock" else None}
    (out_dir / "ids.txt").write_text("\n".join(r["id"] for r in records) + "\n", encoding="utf-8")
    result = _score_and_report(records, preds, meta, out_dir, p)
    o = result["overall"]
    print(f"  Kategorie {o['category_accuracy']}, Feld-F1 {o['field_micro']['f1']}, exakt {o['exact_record_accuracy']}, "
          f"Fehler {o['errors']} -> {out_dir / 'report.md'}")


def cmd_score(args, p) -> None:
    run_dir = Path(args.run_dir)
    meta = json.loads((run_dir / "metrics.json").read_text(encoding="utf-8"))["meta"]
    ids = (run_dir / "ids.txt").read_text(encoding="utf-8").split()
    from evaluation.benchmark import harness

    by_id = {r["id"]: r for r in harness.load_records(p["splits"], SPLITS, "extraction")}
    records = [by_id[i] for i in ids if i in by_id]
    preds = {pr["id"]: pr for pr in read_jsonl(run_dir / "predictions.jsonl")}
    result = _score_and_report(records, preds, meta, run_dir, p)
    print(f"  Feld-F1 {result['overall']['field_micro']['f1']} -> {run_dir / 'report.md'}")


def cmd_pii(args, p) -> None:
    from evaluation.benchmark import harness
    from evaluation.benchmark.pii.run import run_detectors
    from evaluation.benchmark.report import pii_markdown

    records = harness.load_records(p["splits"], args.split, "pii", args.source)
    if args.sample:
        records = harness.stratified_sample(records, args.sample, keep_adversarial=True)
    run_name = args.run_name or f"{datetime.now():%Y%m%d-%H%M}_pii_{'-'.join(args.split)}"
    out_dir = p["runs"] / run_name
    results = run_detectors(records, args.detectors, out_dir)
    meta = {"run": run_name, "splits": args.split, "generated_at": datetime.now().isoformat(timespec="seconds"),
            "n_records": len(records), "n_gold_spans": sum(len(r["pii_spans"]) for r in records),
            "detectors": args.detectors}
    (out_dir / "metrics.json").write_text(json.dumps({"meta": meta, "results": results}, ensure_ascii=False, indent=1),
                                          encoding="utf-8")
    (out_dir / "report.md").write_text(pii_markdown(meta, results), encoding="utf-8")
    for d, r in results.items():
        o = r["overall"]
        print(f"  {d}: Maskierung R {o['masking']['recall']} P {o['masking']['precision']} F2 {o['masking']['f2']} · "
              f"Leckage Werte {o['leakage_values']} · {r['ms_per_text']} ms/Text")
    print(f"  -> {out_dir / 'report.md'}")


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Interner Benchmark der Inbound-Pipeline", prog="cli.py")
    parser.add_argument("--data-dir", help="Datenordner (Standard: $INBOUND_EVAL_DATA oder ~/data/inbound-eval)")
    sub = parser.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("download")
    s.add_argument("--only", nargs="+")
    s.add_argument("--force", action="store_true")
    s = sub.add_parser("convert")
    s.add_argument("--only", nargs="+")
    for name in ("generate", "prepare"):
        s = sub.add_parser(name)
        s.add_argument("--seed", type=int, default=20261223)
        s.add_argument("--per-template", type=int, default=25)
        s.add_argument("--adversarial-per-kind", type=int, default=18)
        if name == "prepare":
            s.add_argument("--only", nargs="+")
            s.add_argument("--force", action="store_true")
            s.add_argument("--refreeze", action="store_true")
    s = sub.add_parser("split")
    s.add_argument("--refreeze", action="store_true", help="Testset neu einfrieren (nur bewusst!)")
    s = sub.add_parser("sample")
    s.add_argument("--n", type=int, default=40)
    s = sub.add_parser("datasets")
    s.add_argument("--out")
    s = sub.add_parser("run")
    s.add_argument("--split", nargs="+", default=["dev"], choices=SPLITS)
    s.add_argument("--model", default="mock")
    s.add_argument("--sample", type=int, help="geschichtete Stichprobe dieser Größe (Manipulationen immer komplett)")
    s.add_argument("--limit", type=int)
    s.add_argument("--ids", help="Datei mit IDs (eine je Zeile), ersetzt --sample")
    s.add_argument("--source", nargs="+")
    s.add_argument("--use-case", nargs="+")
    s.add_argument("--difficulty", nargs="+")
    s.add_argument("--no-adversarial", action="store_true", help="Manipulationen nicht automatisch ergänzen")
    s.add_argument("--mask", default="none", choices=["none", "regex", "ner", "combo", "gold"])
    s.add_argument("--concurrency", type=int, default=1)
    s.add_argument("--no-injection-field", action="store_true", help="Profil ohne Feld injection_suspected")
    s.add_argument("--run-name")
    s = sub.add_parser("score")
    s.add_argument("run_dir")
    s = sub.add_parser("pii")
    s.add_argument("--split", nargs="+", default=["dev"], choices=SPLITS)
    s.add_argument("--detectors", nargs="+", default=["regex", "ner", "combo"], choices=["regex", "ner", "combo"])
    s.add_argument("--source", nargs="+")
    s.add_argument("--sample", type=int)
    s.add_argument("--run-name")
    args = parser.parse_args(argv)
    p = _paths(args)
    if args.cmd == "prepare":
        cmd_download(args, p)
        cmd_convert(args, p)
        cmd_generate(args, p)
        cmd_split(args, p)
        return
    {"download": cmd_download, "convert": cmd_convert, "generate": cmd_generate, "split": cmd_split,
     "sample": cmd_sample, "datasets": cmd_datasets, "run": cmd_run, "score": cmd_score, "pii": cmd_pii}[args.cmd](args, p)


if __name__ == "__main__":
    main()
