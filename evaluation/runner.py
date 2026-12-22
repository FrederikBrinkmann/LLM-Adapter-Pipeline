"""
Evaluation Runner: schickt Testmails durch die echte Pipeline und vergleicht mit dem Gold-Standard.

Usage:
    python -m evaluation.runner --models gpt-5.2                 # Versicherung, 100 synthetische Mails
    python -m evaluation.runner --models gpt-5.2 --limit 20
    python -m evaluation.runner --use-case kundenservice --models gpt-5.2
    python -m evaluation.runner --use-case all --models mock      # Rauchtest ohne API-Key

Versicherung nutzt den bisherigen Gold-Standard (evaluation/data). Das Ergebnis der neuen
Pipeline wird dafür in das alte, flache Ticket-Format zurückübersetzt, damit die Werte mit
früheren Läufen vergleichbar bleiben. Kundenservice und Bestellung nutzen die Beispielmails
der Demo als kleine Gold-Menge (Kategorie und Feldwerte).
"""
from __future__ import annotations

import argparse
import asyncio
import copy
import json
import logging
import time
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

from backend.app.demo.samples import SAMPLES
from backend.app.demo.usecases import DEMO_USE_CASES
from backend.app.llm.registry import get_model
from backend.app.llm.setup import initialize_models
from backend.app.pipeline.analyze import EmailInput, analyze
from backend.app.usecases.config import UseCaseConfig

from .config import DEFAULT_TIMEOUT_SECONDS, EMAILS_FILE, GOLD_FILE, RESULTS_DIR, RESULTS_FILE
from .embedding_utils import backend_name, embedding_similarity
from .metrics import EvaluationMetrics, print_field_comparison

logger = logging.getLogger(__name__)
SPECS = {spec["slug"]: spec for spec in DEMO_USE_CASES}
ALIASES = {"versicherung": "versicherung-schaden", "bestellung": "bestellung-erp"}

# Felder, die im alten Gold-Standard als "missing" geführt werden können
LEGACY_OPTIONAL = ["claimant_email", "claimant_phone", "claim_date", "incident_date", "incident_location",
                   "policy_number", "claim_amount", "claimant_name"]


def _config(slug: str) -> UseCaseConfig:
    data = copy.deepcopy(SPECS[slug]["config"])
    for cat in data["categories"]:
        cat["connector_ids"] = [1]  # für die Auswertung egal, verhindert nur den Prüfgrund no_connector
    if slug == "versicherung-schaden":
        # Der alte Gold-Standard kennt zusätzlich das Meldedatum
        data["common_fields"].append({"name": "claim_date", "label": "Meldedatum", "type": "date",
                                      "description": "Datum der Schadenmeldung, nur wenn ausdrücklich genannt"})
    return UseCaseConfig.model_validate(data)


def to_legacy(analysis) -> dict[str, Any]:
    """Pipeline-Ergebnis in das flache Ticket-Format des Gold-Standards übersetzen."""
    values = analysis.values()
    legacy = {
        "summary": analysis.summary,
        "subject": None,
        "claim_type": analysis.category,
        "priority": analysis.priority,
        **{k: values.get(k) for k in ["claimant_name", "claimant_email", "claimant_phone", "description",
                                      "policy_number", "claim_date", "incident_date", "incident_location",
                                      "claim_amount"]},
    }
    legacy["missing_fields"] = [f for f in LEGACY_OPTIONAL if legacy.get(f) in (None, "")]
    return legacy


def _same(pred: Any, gold: Any) -> bool:
    if isinstance(pred, (int, float)) and isinstance(gold, (int, float)):
        return abs(float(pred) - float(gold)) <= 0.01 * max(abs(float(gold)), 1)
    if isinstance(pred, str) and isinstance(gold, str):
        if pred.strip().lower() == gold.strip().lower():
            return True
        return len(gold) > 25 and embedding_similarity(pred, gold) >= 0.85
    return pred == gold


class EvaluationRunner:
    def __init__(self) -> None:
        RESULTS_DIR.mkdir(exist_ok=True)
        self.results: list[dict] = []
        self.metrics = EvaluationMetrics()

    # --- Daten ---
    @staticmethod
    def load_insurance(limit: Optional[int]) -> list[tuple[str, str, dict]]:
        emails = {e["id"]: e["email_text"] for e in json.loads(EMAILS_FILE.read_text("utf-8")).get("emails", [])}
        gold = {
            label["id"]: label["suggested"]
            for label in json.loads(GOLD_FILE.read_text("utf-8")).get("labels", [])
            if label.get("status") == "ok" and label.get("suggested")
        }
        items = [(eid, emails[eid], gold[eid]) for eid in emails if eid in gold]
        return items[:limit] if limit else items

    @staticmethod
    def load_samples(slug: str, limit: Optional[int]) -> list[tuple[str, str, dict]]:
        items = []
        for i, s in enumerate(SAMPLES[slug]):
            expected = {"category": s["classify"]["category"],
                        **{k: f["value"] for k, f in s["extract"]["fields"].items()}}
            items.append((f"{slug}-{i + 1}", s["text"], expected))
        return items[:limit] if limit else items

    # --- Lauf ---
    async def evaluate_single(self, slug: str, model_id: str, email_id: str, text: str, expected: dict) -> dict:
        result: dict[str, Any] = {"use_case": slug, "model_id": model_id, "email_id": email_id,
                                  "timestamp": datetime.now().isoformat()}
        try:
            model = get_model(model_id)
            start = time.perf_counter()
            analysis = await asyncio.wait_for(analyze(model, _config(slug), EmailInput(text=text)),
                                              timeout=DEFAULT_TIMEOUT_SECONDS)
            result["time_ms"] = round((time.perf_counter() - start) * 1000, 1)
            result["status"] = "success"
            result["confidence"] = analysis.confidence
            result["review_reasons"] = analysis.review_reasons
            result["usage"] = analysis.usage
            if slug == "versicherung-schaden":
                response = to_legacy(analysis)
                result["response"] = response
                result.update(self.metrics.compute_all(response, expected))
            else:
                predicted = {"category": analysis.category, **analysis.values()}
                hits = {k: _same(predicted.get(k), v) for k, v in expected.items()}
                result["response"] = predicted
                result["field_hits"] = hits
                result["field_accuracy"] = round(100 * sum(hits.values()) / len(hits), 1)
                result["category_correct"] = hits["category"]
            # Passt die Prüfentscheidung? Ein Fehler sollte nicht ohne Prüfung durchgehen.
            result["auto_delivered"] = not analysis.review_reasons
        except asyncio.TimeoutError:
            result.update(status="error", error=f"Timeout nach {DEFAULT_TIMEOUT_SECONDS}s")
        except Exception as exc:  # noqa: BLE001 - Auswertung soll weiterlaufen
            logger.exception("Fehler bei %s/%s", model_id, email_id)
            result.update(status="error", error=str(exc))
        return result

    async def run(self, slugs: list[str], model_ids: list[str], limit: Optional[int], verbose: bool) -> list[dict]:
        print(f"Ähnlichkeit weicher Felder: {backend_name()}")
        for slug in slugs:
            items = self.load_insurance(limit) if slug == "versicherung-schaden" else self.load_samples(slug, limit)
            for model_id in model_ids:
                print(f"\n{slug} · {model_id} · {len(items)} Mails")
                for n, (email_id, text, expected) in enumerate(items, 1):
                    r = await self.evaluate_single(slug, model_id, email_id, text, expected)
                    self.results.append(r)
                    if r["status"] == "success":
                        print(f"  [{n}/{len(items)}] {email_id}: {r['field_accuracy']:.0f} %"
                              f"{'' if r['auto_delivered'] else '  (Prüfung)'}")
                        if verbose and slug == "versicherung-schaden":
                            print_field_comparison(r["response"], expected)
                    else:
                        print(f"  [{n}/{len(items)}] {email_id}: Fehler {r.get('error', '')[:60]}")
        return self.results

    def save_results(self, filepath: Optional[Path] = None) -> None:
        filepath = filepath or RESULTS_FILE
        ok = [r for r in self.results if r["status"] == "success"]
        filepath.write_text(json.dumps({
            "generated_at": datetime.now().isoformat(),
            "summary": {"total_tests": len(self.results), "successful": len(ok), "failed": len(self.results) - len(ok)},
            "results": self.results,
        }, indent=2, ensure_ascii=False), encoding="utf-8")
        print(f"\nErgebnisse gespeichert: {filepath}")

    def print_summary(self) -> None:
        groups: dict[tuple[str, str], list[dict]] = {}
        for r in self.results:
            groups.setdefault((r["use_case"], r["model_id"]), []).append(r)
        print("\n" + "=" * 64 + "\nZUSAMMENFASSUNG\n" + "=" * 64)
        for (slug, model_id), rows in sorted(groups.items()):
            ok = [r for r in rows if r["status"] == "success"]
            if not ok:
                print(f"\n{slug} · {model_id}: alle {len(rows)} Tests fehlgeschlagen")
                continue

            def avg(key: str) -> float:
                vals = [float(r[key]) for r in ok if r.get(key) is not None]
                return sum(vals) / len(vals) if vals else 0.0

            auto = sum(1 for r in ok if r["auto_delivered"]) / len(ok) * 100
            print(f"\n{slug} · {model_id}")
            print(f"  Tests:              {len(ok)}/{len(rows)} erfolgreich")
            print(f"  Feldgenauigkeit:    {avg('field_accuracy'):.1f} %")
            if slug == "versicherung-schaden":
                print(f"  Kritische Felder:   {avg('critical_field_accuracy'):.1f} %")
                print(f"  Fehlende Felder F1: {avg('missing_fields_f1'):.2f}")
            else:
                print(f"  Kategorie richtig:  {sum(1 for r in ok if r['category_correct']) / len(ok) * 100:.0f} %")
            print(f"  Ohne Prüfung:       {auto:.0f} %")
            print(f"  Ø Sicherheit:       {avg('confidence') * 100:.0f} %")
            print(f"  Ø Zeit:             {avg('time_ms'):.0f} ms")


async def main() -> None:
    parser = argparse.ArgumentParser(description="Auswertung der Pipeline gegen Gold-Daten")
    parser.add_argument("--use-case", default="versicherung",
                        help="versicherung, kundenservice, bestellung oder all")
    parser.add_argument("--models", nargs="+", help="Modell-IDs (Standard: Standardmodell des Servers)")
    parser.add_argument("--limit", type=int, help="Höchstens so viele Mails je Use-Case")
    parser.add_argument("--verbose", action="store_true", help="Feldvergleich je Mail ausgeben")
    parser.add_argument("--output", type=Path, help="Ergebnisdatei (Standard: evaluation/results/evaluation_results.json)")
    args = parser.parse_args()

    from backend.app.config import settings

    # Die gewählten Modelle immer verfügbar machen, auch wenn die Umgebung andere freigibt
    wanted = args.models or [settings.llm_default_model]
    settings.llm_model_ids = list(dict.fromkeys([*settings.llm_model_ids, *wanted]))
    if settings.llm_default_model not in settings.llm_model_ids:
        settings.llm_default_model = wanted[0]
    initialize_models()

    slugs = list(SPECS) if args.use_case == "all" else [ALIASES.get(args.use_case, args.use_case)]
    unknown = [s for s in slugs if s not in SPECS]
    if unknown:
        parser.error(f"Unbekannter Use-Case: {unknown}")
    runner = EvaluationRunner()
    await runner.run(slugs, wanted, args.limit, args.verbose)
    runner.save_results(args.output)
    runner.print_summary()


if __name__ == "__main__":
    asyncio.run(main())
