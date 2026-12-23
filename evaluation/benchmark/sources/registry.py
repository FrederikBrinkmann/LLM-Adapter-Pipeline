"""Verzeichnis der Datenquellen mit Lizenz, Herkunft und Eignung (Stand der Prüfung: 23.12.2026).

Gepinnte Download-URLs und sha256 je Datei stehen in pins.json. Drittdaten werden NICHT ins Git
eingecheckt; nur Skripte, Manifeste (IDs) und eine kleine Stichprobe der eigenen synthetischen Daten.

commercial: "ja" = kommerzielle (auch interne) Nutzung erlaubt; "nein" = nur nicht-kommerziell;
            "unklar" = vor Nutzung juristisch prüfen. Quellen mit "nein"/"unklar" sind nicht im Benchmark.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

PINS_FILE = Path(__file__).with_name("pins.json")


@dataclass(frozen=True)
class Source:
    key: str
    name: str
    homepage: str
    license: str
    commercial: str
    redistribution: str
    language: str
    modality: str
    real_personal_data: str
    label_quality: str
    fields: str
    used_for: str
    tracks: tuple[str, ...]
    notes: str = ""
    attribution: str = ""
    in_benchmark: bool = True
    extra: dict = field(default_factory=dict)


SOURCES: tuple[Source, ...] = (
    Source(
        "synthetic_de", "Eigener Generator (Vorlagen + Faker de_DE)", "evaluation/benchmark/generator/",
        "intern (RAUM5)", "ja", "ja (eigene Daten)", "de, en", "Text (Mail)", "nein, synthetisch",
        "Ground Truth by construction (kein LLM)",
        "alle Felder des Eval-Profils, Kategorie, PII-Spans, Risiko-Flags, Manipulationen",
        "Extraktion, Klassifikation, PII, Adversarial", ("extraction", "pii"),
    ),
    Source(
        "sinabis", "sinabis-1k synthetic ZUGFeRD/XRechnung",
        "https://huggingface.co/datasets/sinabis-group/sinabis-1k-synthetic-zugferd-xrechnung",
        "CC-BY-4.0", "ja", "ja, mit Namensnennung", "de", "PDF-Textschicht + CII-XML (Anhang/OCR-Szenario)",
        "nein, synthetisch", "aus dem XML erzeugt, KoSIT-validiert (laut Karte)",
        "Rechnungsnummer, Datum, Fälligkeit, Verkäufer, USt-IdNr., Netto/USt/Brutto, Währung, IBAN/BIC (XML)",
        "Eingangsrechnung als Anhangtext", ("extraction",),
        notes="enge Domäne (Energie, 26 Verkäufer); Käufer meist der Herausgeber selbst",
        attribution="sinabis group, CC BY 4.0",
    ),
    Source(
        "bks_xrechnung", "KoSIT XRechnung-Testsuite (Gold: bks-lab/xrechnung-invoice-fields)",
        "https://huggingface.co/datasets/bks-lab/xrechnung-invoice-fields",
        "Apache-2.0", "ja", "ja", "de", "XML (UBL/CII), von uns als Rechnungstext gerendert",
        "nein, fiktiv (Platzhalter wie [seller name])", "aus offiziellen Testfällen abgeleitet",
        "Rechnungsnummer, Datum, Fälligkeit, USt-IdNr., IBAN, Netto/USt/Brutto, Währung",
        "Eingangsrechnung als Anhangtext (Grenzfälle: Gutschrift, Reverse Charge ...)", ("extraction",),
        notes="Basis: github.com/itplr-kosit/xrechnung-testsuite (Apache-2.0); Platzhalternamen werden nicht bewertet",
        attribution="KoSIT / bks-lab, Apache-2.0",
    ),
    Source(
        "gretel_de", "gretelai/synthetic_pii_finance_multilingual (German test)",
        "https://huggingface.co/datasets/gretelai/synthetic_pii_finance_multilingual",
        "Apache-2.0", "ja", "ja", "de", "Text (Finanzdokumente)", "nein, synthetisch (LLM-generiert)",
        "LLM + GLiNER, LLM-Judge-gefiltert; verrauscht (fehlende/ falsche Spans)",
        "PII-Spans: Name, Firma, Adresse, IBAN, BIC, E-Mail, Telefon, Geburtsdatum, Kennnummern",
        "PII-Erkennung", ("pii",), notes="keine Beträge/Rechnungsnummern; deutsche Texte mit ausländischen Werten",
        attribution="Gretel.ai, Apache-2.0",
    ),
    Source(
        "syntriq_de", "syntriq/german-pii-benchmark (test)", "https://huggingface.co/datasets/syntriq/german-pii-benchmark",
        "Apache-2.0", "ja", "ja", "de", "Text (26 Dokumenttypen inkl. Mails)", "nein, Faker-Werte",
        "Werte mit Prüfziffern, Vorlagen LLM-geschrieben; Firmennamen/USt-IdNr. bewusst ungelabelt",
        "PII-Spans: Person, Adresse, E-Mail, Telefon, IBAN, Geburtsdatum, Steuer-ID, Kfz, Ausweis ...",
        "PII-Erkennung", ("pii",), notes="das Modell syntriq/tarn-* ist mit denselben Generatoren trainiert",
        attribution="syntriq, Apache-2.0",
    ),
    Source(
        "easyoctopus_de", "EasyOctopus/german-support-pii-data (test)",
        "https://huggingface.co/datasets/EasyOctopus/german-support-pii-data",
        "Apache-2.0", "ja", "ja", "de", "Text (kurze Supportnachrichten)", "nein, fiktiv",
        "Vorlagen mit Gold-Spans", "PII-Spans inkl. IBAN, BIC, Organisation, Steuer-ID", "PII-Erkennung", ("pii",),
        attribution="EasyOctopus, Apache-2.0",
    ),
    Source(
        "openpii_de", "ai4privacy/pii-masking-openpii-1m (deutscher Ausschnitt der Validierung)",
        "https://huggingface.co/datasets/ai4privacy/pii-masking-openpii-1m",
        "CC-BY-4.0", "ja", "ja, mit Namensnennung", "de", "Text", "nein, synthetisch",
        "Spans mit Zeichen-Offsets, vom Herausgeber generiert", "Vorname, Nachname, Adresse, E-Mail, Telefon, Ausweis-/Steuernummern",
        "PII-Erkennung", ("pii",), notes="kein IBAN/BIC; per HTTP-Range nur ein 10-MB-Ausschnitt (de-DE)",
        attribution="Ai4Privacy / Ai Suisse SA, CC BY 4.0",
    ),
    Source(
        "german_emails", "jonas-is-coding/german-emails", "https://huggingface.co/datasets/jonas-is-coding/german-emails",
        "MIT (nur im README-Text, keine Metadaten)", "ja (geringe Sicherheit)", "ja", "de", "Text (Mail)",
        "nein, vermutlich LLM-generiert", "Kategorie je Mail, viele Fast-Duplikate",
        "Kategorie (Reklamation, Kündigung, Newsletter/Werbung, Anfrage, Bewerbung)", "Klassifikation", ("extraction",),
        notes="Kategorien Bestellbestätigung, Terminbestätigung, Support-Anfrage nicht eindeutig abbildbar -> ausgelassen",
    ),
    Source(
        "bitext", "Bitext customer support (27K)",
        "https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset",
        "CDLA-Sharing-1.0", "ja", "nur unter derselben Lizenz", "en", "Text (Chat-Anfragen, kurz)",
        "nein, synthetisch/kuratiert", "Intent je Anfrage, von Linguisten kuratiert",
        "Intent -> Kategorie (Bestellung, Reklamation, Adressänderung, Kündigung, Sonstiges)", "Klassifikation (englisch)",
        ("extraction",), notes="kurze Chat-Sätze statt Mails; nur eindeutig abbildbare Intents",
    ),
)

# Geprüft, aber bewusst NICHT im Benchmark (Lizenz oder Datenherkunft)
EXCLUDED: tuple[tuple[str, str, str, str], ...] = (
    ("ai4privacy/pii-masking-200k", "https://huggingface.co/datasets/ai4privacy/pii-masking-200k",
     "eigene Lizenz: frei nur bis 3 Mitarbeitende, sonst Firmenlizenz", "nein (ohne Lizenz)"),
    ("ai4privacy/pii-masking-300k / -400k", "https://huggingface.co/datasets/ai4privacy/pii-masking-400k",
     "nur akademisch/nicht-kommerziell", "nein"),
    ("ai4privacy/open-pii-masking-500k", "https://huggingface.co/datasets/ai4privacy/open-pii-masking-500k-ai4privacy",
     "widersprüchlich (leere Lizenzdatei, Llama-Lizenzbedingungen)", "unklar"),
    ("Tobi-Bueck/customer-support-tickets", "https://huggingface.co/datasets/Tobi-Bueck/customer-support-tickets",
     "CC-BY-NC-4.0", "nein"),
    ("FUNSD", "https://guillaumejaume.github.io/FUNSD/", "nur nicht-kommerzielle Forschung, echte Scans", "nein"),
    ("XFUND (de)", "https://github.com/doc-analysis/XFUND", "keine Lizenzdatei (Umfeld CC BY-NC-SA)", "unklar"),
    ("SROIE", "https://rrc.cvc.uab.es/?ch=13", "Originallizenz nicht auffindbar, echte Belege", "unklar"),
    ("DocILE", "https://github.com/rossumai/docile", "Datenzugang nur für Forschung auf Antrag", "unklar"),
    ("CORD v2", "https://huggingface.co/datasets/naver-clova-ix/cord-v2",
     "CC-BY-4.0, aber indonesische Kassenbons ohne IBAN/USt-IdNr.; nur Bilder (Anhang/OCR-Szenario, später)", "ja"),
    ("FATURA", "https://zenodo.org/records/10371464", "CC-BY-4.0; nur Bilder, 690 MB (Anhang/OCR-Szenario, später)", "ja"),
    ("katanaml-org/invoices-donut-data-v1", "https://huggingface.co/datasets/katanaml-org/invoices-donut-data-v1",
     "MIT; nur Bilder ohne OCR-Text (Anhang/OCR-Szenario, später)", "ja"),
    ("mychen76/invoices-and-receipts_ocr_v1", "https://huggingface.co/datasets/mychen76/invoices-and-receipts_ocr_v1",
     "keine Lizenz, Herkunft unklar", "unklar"),
    ("ZUGFeRD/corpus", "https://github.com/ZUGFeRD/corpus",
     "Apache-2.0, enthält aber teils echte Rechnungen; für Anhang-Szenario (PDF+XML) später", "ja (mit Vorbehalt)"),
    ("CUAD", "https://huggingface.co/datasets/theatticusproject/cuad",
     "CC-BY-4.0; englische SEC-Verträge, passt nicht zu Mails", "ja"),
    ("GermEval 2014 NER", "https://huggingface.co/datasets/GermanEval/germeval_14",
     "CC-BY-4.0, aber echte Personennamen und Ladeskript (trust_remote_code)", "ja (nicht genutzt)"),
)

SOURCE_BY_KEY = {s.key: s for s in SOURCES}


def pins() -> dict[str, list[dict]]:
    return json.loads(PINS_FILE.read_text(encoding="utf-8"))
