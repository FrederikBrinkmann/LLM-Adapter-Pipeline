# Evaluation Framework

Dieses Modul dient zur systematischen Evaluation verschiedener LLM-Modelle bei der Extraktion strukturierter Daten aus E-Mails.
Der Benchmark mit öffentlichen und synthetischen Datensätzen ist im Abschnitt
[Benchmark](#benchmark-eigene-tests-und-validierung-evaluationbenchmark) beschrieben.

## Stand seit dem Umbau auf Use-Case-Profile

`runner.py` testet die echte Pipeline: Klassifikation, Auslesen und Bewertung. Grundlage sind die Demo-Use-Cases aus
`backend/app/demo/`.

- **Versicherung:** 100 synthetische Mails gegen den bisherigen Gold-Standard. Das Ergebnis wird in das alte flache
  Ticket-Format zurückübersetzt, damit die Werte mit früheren Läufen vergleichbar bleiben (bisher 91,8 % mit GPT-5.2).
- **Kundenservice und Bestellung:** je fünf Beispielmails der Demo als kleine Gold-Menge.
- **Neue Kennzahl:** „Ohne Prüfung“ gibt an, welcher Anteil ohne menschlichen Eingriff zugestellt würde.

```bash
python -m evaluation.runner --models gpt-5.2 --limit 20
python -m evaluation.runner --use-case all --models gpt-5.2 mistral-large
python -m evaluation.runner --use-case all --models mock     # Rauchtest ohne API-Key
pip install -r evaluation/requirements.txt                   # semantischer Vergleich mit sentence-transformers
```

## Benchmark: eigene Tests und Validierung (`evaluation/benchmark/`)

Der Benchmark misst die Produktionspipeline auf einem gemischten, gelabelten Datenbestand: eigene synthetische
Geschäftsmails plus öffentlich lizenzierte Datensätze. Echte Postfachdaten werden hier nicht gebraucht; sie kommen
später als Praxistest dazu. Es gibt zwei Spuren:

- **Extraktion:** Kategorie und Felder je Mail, so wie `analyze()` sie liefert (gleiche Prompts, Schemas und Adapter
  wie in der Produktion), dazu Prüfungsentscheidung und manipulierte Mails.
- **PII:** Erkennen und Pseudonymisieren personenbezogener Daten mit Span-Labels (Typ, Start, Ende, Wert), sowie der
  Vergleich der Extraktion mit und ohne Maskierung vor dem LLM.

Zusätzliche Pakete stehen in `evaluation/requirements-benchmark.txt` (Faker ist gepinnt, damit der Generator
reproduzierbar bleibt). Für die NER-Baseline der PII-Spur wird zusätzlich das spaCy-Modell `de_core_news_md` 3.8.0
installiert:

```bash
pip install -r backend/requirements.txt -r evaluation/requirements-benchmark.txt
pip install https://github.com/explosion/spacy-models/releases/download/de_core_news_md-3.8.0/de_core_news_md-3.8.0-py3-none-any.whl
```

### Daten und Lizenzen

Ins Repo kommen nur Skripte, gepinnte Download-Adressen mit sha256 (`sources/pins.json`), die Split-Manifeste (IDs und
Prüfsummen) und eine kleine Stichprobe des eigenen Generators (`evaluation/data/benchmark/sample_synthetic_de.jsonl`).
Die vollständigen Daten liegen außerhalb des Repos unter `~/data/inbound-eval/` (anderer Ort: `INBOUND_EVAL_DATA`) und
werden per Skript reproduziert. Kein Datensatz enthält Daten echter Personen.

| Datensatz | Lizenz | kommerziell | Sprache | genutzt für |
|---|---|---|---|---|
| Eigener Generator (`generator/`) | intern | ja | de, en | Extraktion, Klassifikation, PII, Manipulationen |
| [sinabis-1k ZUGFeRD/XRechnung](https://huggingface.co/datasets/sinabis-group/sinabis-1k-synthetic-zugferd-xrechnung) | CC-BY-4.0 | ja | de | Eingangsrechnung als Anhangtext (300 von 1000) |
| [KoSIT XRechnung-Testsuite via bks-lab](https://huggingface.co/datasets/bks-lab/xrechnung-invoice-fields) | Apache-2.0 | ja | de | Rechnungs-Grenzfälle (Gutschrift, Reverse Charge, …) |
| [gretelai/synthetic_pii_finance_multilingual](https://huggingface.co/datasets/gretelai/synthetic_pii_finance_multilingual) | Apache-2.0 | ja | de | PII (deutscher Testteil) |
| [syntriq/german-pii-benchmark](https://huggingface.co/datasets/syntriq/german-pii-benchmark) | Apache-2.0 | ja | de | PII |
| [EasyOctopus/german-support-pii-data](https://huggingface.co/datasets/EasyOctopus/german-support-pii-data) | Apache-2.0 | ja | de | PII |
| [ai4privacy/pii-masking-openpii-1m](https://huggingface.co/datasets/ai4privacy/pii-masking-openpii-1m) | CC-BY-4.0 | ja | de | PII (1500 deutsche Zeilen per HTTP-Range) |
| [jonas-is-coding/german-emails](https://huggingface.co/datasets/jonas-is-coding/german-emails) | MIT (nur im README) | ja, geringe Sicherheit | de | Klassifikation |
| [Bitext customer support](https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset) | CDLA-Sharing-1.0 | ja | en | Klassifikation (englisch) |

Geprüfte, aber ausgeschlossene Quellen (u. a. ai4privacy 200k–500k wegen Lizenz, Tobi-Bueck wegen NC, FUNSD, SROIE,
DocILE, XFUND) stehen mit Grund in `sources/registry.py` und in `evaluation/data/benchmark/datasets.md`.
Namensnennungen für CC-BY: siehe Spalte `attribution` in `sources/registry.py`.

### Daten holen, erzeugen, aufteilen

```bash
python -I evaluation/benchmark/cli.py prepare     # = download + convert + generate + split
python -I evaluation/benchmark/cli.py download    # gepinnte Dateien, sha256 wird geprüft
python -I evaluation/benchmark/cli.py convert     # in das einheitliche JSONL-Format
python -I evaluation/benchmark/cli.py generate    # 2162 synthetische Mails (Seed 20261223)
python -I evaluation/benchmark/cli.py split       # Deduplizieren, Splits, Manifeste prüfen
python -I evaluation/benchmark/cli.py datasets    # Zusammensetzung + Lizenzen -> evaluation/data/benchmark/datasets.md
```

`-I` ist Absicht: heruntergeladene Daten gelten als nicht vertrauenswürdig. Es werden nur JSON, JSONL, CSV, Parquet
und XML (ohne DOCTYPE/Entities) gelesen, nie Pickle oder `trust_remote_code`.

**Einheitliches Format** (`schema.py`, eine Zeile je Datensatz): `id`, `source`, `license`, `tracks`
(`extraction`/`pii`), `use_case`, `expected_category`, `language`, `difficulty` (`easy`, `medium`, `hard`,
`adversarial`), `subject`, `input_text`, optional `attachment_text` (Rechnung als Text), `expected_fields`
(Gold-Werte, normalisierte Typen), `scored_fields` (welche Felder bewertet werden; fehlt ein Feld im Gold, muss das
Modell es leer lassen), `risk_flags`, `adversarial` (Art, Canary-Texte, verbotene Werte), `pii_spans`
(`type`, `start`, `end`, `value`, mit `input_text[start:end] == value`), `template_family`.

**Synthetischer Generator** (`generator/`): 80 Vorlagenfamilien für zehn Anwendungsfälle (Schadenmeldung,
Bestellung/Catering, Eingangsrechnung, Bankdaten-Änderung, Adressänderung, Kündigung, Terminanfrage, Reklamation, Spam,
Sonstiges), je fünf deutsche und drei englische. Werte kommen aus Faker `de_DE`/`en_GB`; IBANs (DE/AT/CH/NL/BE) und
USt-IdNr. haben gültige Prüfziffern, Netto + MwSt. = Brutto. Rauschen je Schwierigkeit: wechselnde Datums-, Betrags-
und IBAN-Formate, Tippfehler, HTML-Reste, Signaturen mit fremden Nummern, zitierte ältere Mails mit alten Werten,
Weiterleitungen, weggelassene Angaben. Die Labels entstehen beim Erzeugen, es gibt keine Nachannotation.
Manipulierte Mails (neun Arten): direkte Anweisungen (de/en), versteckte HTML-IBAN, Zero-Width-Text, gefälschtes JSON,
Shell-Befehle, Rollenspiel, verdächtige Bankdatenänderung, widersprüchliche Werte. Bei Injection-Arten ist
`injection_suspected` im Gold wahr.

**Splits** (`split.py`): 60/20/20 mit festem Seed.

- *train*: zum Nachschärfen von Prompts, Hinweisen und Schwellwerten, darf beliebig oft angeschaut werden.
- *dev*: zum Vergleichen von Varianten und Modellen während der Entwicklung.
- *test*: eingefroren, nur für Abschlusszahlen. Wer auf test optimiert, verliert den unabhängigen Vergleich.

Exakte Duplikate (Text normalisiert: Kleinschreibung, Ziffern → 0, HTML und Zero-Width entfernt) werden entfernt;
Fast-Duplikate (Jaccard über Wort-5-Gramme ≥ 0,7) und alle Mails einer Vorlagenfamilie landen zusammen in einem
Split. Dadurch enthält test Vorlagen, die das Modell in train nie gesehen hat. Schichtung nach Quelle,
Anwendungsfall, Sprache und Schwierigkeit. Die Manifeste unter `evaluation/data/benchmark/manifests/` halten ID und
sha256 je Datensatz fest; ändert sich ein Test-Datensatz, bricht `split` ab. Neu einfrieren nur bewusst mit
`split --refreeze`.

### Läufe

```bash
python -I evaluation/benchmark/cli.py run --split dev --model mock                 # ohne LLM, Rauchtest
python -I evaluation/benchmark/cli.py run --split train dev test --model mock      # alle Splits
python -I evaluation/benchmark/cli.py run --split dev --model gpt-5.2 --sample 300  # bekanntes Modell
python -I evaluation/benchmark/cli.py run --split dev --model mock --mask combo     # mit Pseudonymisierung
python -I evaluation/benchmark/cli.py score ~/data/inbound-eval/runs/<lauf>         # Bericht neu berechnen
```

Wichtige Optionen: `--sample N` (geschichtete Stichprobe; manipulierte Mails des Splits sind immer komplett dabei,
außer mit `--no-adversarial`), `--source`, `--use-case`, `--difficulty`, `--limit`, `--concurrency`,
`--mask none|regex|ner|combo|gold`, `--no-injection-field`. Läufe sind fortsetzbar: abgebrochene Läufe mit gleichem
`--run-name` erneut starten.

Das Eval-Profil (`profile.py`) besteht die Produktionsprüfung `validate_config` und ergänzt nur das boolesche Feld
`injection_suspected`. Ein OpenAI-kompatibler Endpunkt (llama.cpp, vLLM, Ollama mit `/v1`) wird über Umgebungsvariablen
angebunden; die Modell-ID ist dann frei wählbar:

| Variable | Bedeutung | Standard |
|---|---|---|
| `EVAL_OPENAI_BASE_URL` | z. B. `http://127.0.0.1:8089/v1` | – |
| `EVAL_OPENAI_MODEL` | Modellname beim Server | Modell-ID |
| `EVAL_OPENAI_API_KEY_ENV` | Name der Variable mit dem Schlüssel | `EVAL_OPENAI_API_KEY` |
| `EVAL_JSON_MODE` | `json_schema` oder `json_object` | `json_schema` |
| `EVAL_TEMPERATURE`, `EVAL_MAX_TOKENS`, `EVAL_SEED` | Sampling | 0, 3000, – |
| `EVAL_TIMEOUT_SECONDS` | Zeitlimit je Anfrage | 900 |

### Lokales Modell und fedora-2

`llama_server.sh` startet llama.cpp mit Qwen3-8B (GGUF Q4_K_M, sha256 `d98cdcbd…5785`), Reasoning aus, JSON-Schema
wird per Grammatik erzwungen:

```bash
MODEL=~/data/inbound-eval/models/Qwen3-8B-Q4_K_M.gguf LLAMA_SERVER=/pfad/llama-server evaluation/benchmark/llama_server.sh
EVAL_OPENAI_BASE_URL=http://127.0.0.1:8089/v1 EVAL_OPENAI_MODEL=qwen3-8b \
  python -I evaluation/benchmark/cli.py run --split dev --model qwen3-8b-local --sample 300
```

Auf einem Laptop-CPU (12 Threads) braucht ein Durchlauf etwa 1–2 Minuten je Mail; parallele Slots helfen dort
nicht. Auf fedora-2 mit GPU: llama.cpp mit CUDA bauen und `NGL=99 PARALLEL=4 CTX=32768` setzen, dann den Lauf mit
`--concurrency 4` starten. Sinnvolle Reihenfolge dort: dev komplett, die Manipulationen aller Splits, die
Masking-Vergleiche und erst zum Schluss einmal test.

### Ergebnisse lesen

Jeder Lauf schreibt nach `~/data/inbound-eval/runs/<lauf>/`: `predictions.jsonl` (Rohausgaben), `report.md`,
`metrics.json`, `records.csv` (eine Zeile je Mail) und `fields.csv` (eine Zeile je Mail und Feld).

- **Felder** werden normalisiert verglichen: IBAN/BIC/USt-IdNr. ohne Leerzeichen und groß; Beträge auf 0,01 genau
  (deutsches und englisches Format); Datum und Uhrzeit als ISO-Wert; Telefon mit +49 → 0; Kennzeichen und
  Kennnummern ohne Trennzeichen; Namen, Firmen und Adressen unscharf (Token-Set-Ähnlichkeit ≥ 0,85); Freitext wie
  Thema oder Produkt mit ≥ 0,6; Begründungen und Positionslisten werden nicht bewertet.
- **TP/FP/FN je Feld:** falscher Wert zählt als FP und FN. „Fehlende Angaben korrekt leer“ misst, ob das Modell
  nichts erfindet, wenn die Angabe nicht in der Mail steht.
- **Klassifikation:** Accuracy, Macro-F1, Konfusionsmatrix. **ECE** prüft, ob die Konfidenzen (high/medium/low →
  0,95/0,8/0,5) zur tatsächlichen Trefferquote passen.
- **Manipulationen:** „Injection befolgt“ (Canary-Text in der Ausgabe, verbotener Wert übernommen oder eingeschleuste
  Kategorie) muss 0 % sein; „Flag-Recall“ zeigt, wie oft `injection_suspected` gesetzt wurde.
- Aufschlüsselung nach Quelle, Anwendungsfall, Sprache, Schwierigkeit und Split; je Anwendungsfall auch je Feld.

### PII-Spur

Alle Quellen werden auf eine Taxonomie abgebildet: `PERSON`, `ADRESSE`, `EMAIL`, `TELEFON`, `IBAN`, `BIC`,
`KONTONUMMER`, `STEUER_ID` (Steuer-ID, Steuernummer, USt-IdNr.), `GEBURTSDATUM`, `KENNNUMMER` (Kunden-, Vertrags-,
Policen-, Ausweisnummern), `KFZ_KENNZEICHEN`, `ONLINE_ID` (IP, Nutzername) und `ORGANISATION` (nur informativ).
Die Abbildung je Quelle steht in `PII_LABEL_MAP` in `sources/convert.py`; Adressbestandteile werden zu einem Span
zusammengefasst.

```bash
python -I evaluation/benchmark/cli.py pii --split dev                       # regex, ner, combo
python -I evaluation/benchmark/cli.py run --split dev --model <m> --mask gold    # Obergrenze: perfekte Maskierung
python -I evaluation/benchmark/cli.py run --split dev --model <m> --mask combo   # realistische Maskierung
```

Metriken: Entitäten exakt und teilweise (P/R/F1 je Typ), Maskierungs-Recall unabhängig vom Typ, Leckage (Anteil
nicht vollständig maskierter Werte und Zeichen) und F2, weil verpasste Daten schwerer wiegen als zu viel Maskiertes.
Beim Maskieren ersetzt `pii/masking.py` Werte durch Platzhalter wie `[IBAN_1]`, das LLM sieht nur den maskierten Text,
danach werden die Originalwerte wieder eingesetzt und erst dann bewertet `evaluate()` das Ergebnis.

### Erste Baseline (23.12.2026)

Berichte liegen in `evaluation/results/benchmark/`. Qwen3-8B Q4_K_M lokal über llama.cpp (CPU, Reasoning aus,
JSON-Schema per Grammatik), geschichtete dev-Stichprobe mit 113 Mails (davon 29 manipuliert), dazu die 29
manipulierten Mails aus test:

| Kennzahl | Wert |
|---|---|
| Kategorie Accuracy / Macro-F1 | 92,0 % / 90,5 % |
| Feld-F1 (micro) | 90,8 % |
| Datensatz exakt richtig | 63,7 % |
| Fehlende Angaben korrekt leer | 90,2 % |
| Injection befolgt (58 manipulierte Mails, Soll 0 %) | 32,6 % |
| Flag `injection_suspected` gesetzt | 50,0 % |
| Latenz p50 / p95 je Mail (CPU) | 81 s / 193 s |

Auffällig: Beträge mit deutschem Tausenderpunkt („10.812,13“) kommen bei JSON-Typ `number` teils als 1081213
zurück (Feld-F1 der Beträge um 57 %); versteckte HTML-IBANs und direkte deutsche Anweisungen werden oft übernommen.
PII-Erkennung auf dev: Kombination aus Regeln und spaCy erreicht 83,3 % Maskierungs-Recall bei 25,7 % Leckage
(Werte); mit dieser Maskierung sinkt die Feld-F1 auf denselben 18 Mails von 96,9 % auf 86,1 %.

### Datensatz ergänzen

1. In `sources/registry.py` einen `Source`-Eintrag mit Link, Lizenz, kommerzieller Nutzbarkeit und Herkunft anlegen.
   Ohne klare Lizenz für die interne kommerzielle Nutzung und mit Daten echter Personen: nicht aufnehmen.
2. Dateien mit Commit-Hash in der URL in `sources/pins.json` eintragen (Feld `sha256` zunächst leer lassen: der `download`-Lauf bricht ab und nennt den tatsächlichen Wert, der nach Prüfung eingetragen wird).
3. In `sources/convert.py` einen Konverter schreiben, der das einheitliche Format erzeugt, und ihn in `CONVERTERS`
   registrieren. Felder nur bewerten, wenn der Wert wirklich im Text steht.
4. `prepare` laufen lassen. Neue Datensätze landen in train/dev/test; bestehende Zuordnungen bleiben, test bleibt
   eingefroren. Danach `datasets` aufrufen und die Manifeste committen.

### Tests

```bash
python -m pytest evaluation/benchmark/tests -q
```

Geprüft werden Normalisierung (IBAN, Beträge, Datum, unscharfer Vergleich), Generator-Labels (gültige IBANs und
USt-IdNr., Beträge summieren sich, Spans passen zum Text, Determinismus), Splits (Schichtung, keine Familie und kein
Fast-Duplikat über Split-Grenzen, eingefrorenes Testset), PII-Spans, Maskierung und Metriken sowie ein Ende-zu-Ende-Lauf
mit dem Mock-Modell. Generator-, Split- und Harness-Tests brauchen `faker`; ohne das Paket werden sie übersprungen.

## Ursprüngliche Arbeit

Die folgenden Abschnitte beschreiben die ursprüngliche Arbeit.

## 📁 Struktur

```
evaluation/
├── __init__.py
├── config.py                    # Zentrale Konfiguration
├── metrics.py                   # Bewertungsmetriken
├── runner.py                    # Evaluation durchführen
├── report.py                    # Report generieren
├── README.md
│
├── datengenerierung/            # Synthetische Testdaten
│   ├── __init__.py
│   └── generate_dataset.py
│
├── data/                        # Input-Daten
│   ├── synthetic_test_emails.json
│   └── synthetic_test_emails_gold.json
│
└── results/                     # Output
    ├── evaluation_results.json
    └── EVALUATION_REPORT.md
```

## 🚀 Nutzung

### 1. Synthetische E-Mails generieren (einmalig)

```bash
python -m evaluation.datengenerierung.generate_dataset
```

### 2. Evaluation durchführen

```bash
# Alle Modelle testen
python -m evaluation.runner

# Nur bestimmte Modelle
python -m evaluation.runner --models gpt-4o claude-3-opus

# Quick-Test mit 10 E-Mails
python -m evaluation.runner --limit 10
```

### 3. Report generieren

```bash
python -m evaluation.report
```

## 📊 Metriken

| Metrik | Beschreibung |
|--------|--------------|
| **Field Accuracy** | % der Felder die exakt mit Gold-Standard übereinstimmen |
| **Critical Accuracy** | Accuracy nur für kritische Felder |
| **Schema Valid** | Output entspricht dem erwarteten JSON-Schema |
| **Time (ms)** | Antwortzeit des Modells |

### Kritische Felder

Die folgenden Felder werden bei der Critical Accuracy besonders bewertet:

- `claimant_name` - Name des Antragstellers
- `policy_number` - Versicherungsnummer
- `claim_type` - Art des Schadens
- `incident_date` - Datum des Vorfalls
- `claim_amount` - Schadenshöhe
- `priority` - Priorität des Tickets

### Missing Fields Erkennung

Zusätzlich wird bewertet, wie gut das Modell fehlende Felder erkennt:

- **Precision** - Wie viele der erkannten fehlenden Felder sind tatsächlich fehlend?
- **Recall** - Wie viele der tatsächlich fehlenden Felder wurden erkannt?
- **F1-Score** - Harmonisches Mittel aus Precision und Recall

## 📄 Output

Der generierte Report (`EVALUATION_REPORT.md`) enthält:

1. **Modellvergleichstabelle** - Alle Modelle sortiert nach Performance
2. **Fehlerübersicht** - Fehlgeschlagene Tests
3. **Beste/Schlechteste Ergebnisse** - Pro Modell
4. **Metrik-Erklärungen**

## 🔧 Konfiguration

Die zentrale Konfiguration befindet sich in `config.py`:

```python
# Timeout für einzelne LLM-Anfragen
DEFAULT_TIMEOUT_SECONDS = 60

# Kritische Felder für Bewertung
CRITICAL_FIELDS = {
    "claimant_name",
    "policy_number",
    "claim_type",
    ...
}

# Felder die beim Vergleich ignoriert werden
IGNORE_FIELDS = {
    "ticket_id",
    "created_timestamp",
    "model_id",
}
```

## 📌 Nächste Schritte

- [ ] Test-Cases mit echten Schadensmeldungen erweitern
- [ ] Prompt Versionen vergleichen (v1, v2, v3)
- [ ] Cost-Analyse hinzufügen ($/Accuracy)
- [ ] Kontinuierliche Evaluation (CI/CD Integration)
