# Datenblatt: Inbound-Lab-Benchmark

Gegliedert nach „Datasheets for Datasets“ (Gebru et al.). Zahlen zur Zusammensetzung stehen in `datasets.md`, das
`cli.py datasets` aus den aktuellen Splits erzeugt.

## Zweck

Interne Messung, wie gut die Inbound-Lab-Pipeline Geschäftsmails einordnet, Felder ausliest, Manipulationsversuche
übersteht und personenbezogene Daten vor dem LLM maskieren kann. Der Bestand ersetzt echte Postfachdaten für die
Entwicklung; Praxistests mit echten Mails kommen getrennt dazu und gehören nicht hierher.

## Zusammensetzung

- 5657 Datensätze nach Deduplizierung, davon 2928 für die Extraktion und 4891 für die PII-Spur (viele zählen für
  beide).
- 2162 synthetische Mails aus dem eigenen Generator (deutsch und englisch, zehn Anwendungsfälle, vier
  Schwierigkeitsstufen inklusive 162 manipulierter Mails).
- Öffentliche Datensätze: Rechnungen (sinabis, KoSIT-Testsuite), Klassifikation (german-emails, Bitext) und
  PII-Korpora mit Span-Labels (Gretel, syntriq, EasyOctopus, ai4privacy openpii).
- Kein Datensatz stammt aus echten Postfächern oder enthält bewusst Daten echter Personen. Alle Quellen sind
  synthetisch oder Testdaten. Zufällige Übereinstimmungen mit echten Namen oder Adressen sind bei Faker-Daten möglich.
- Labels: beim synthetischen Generator entstehen sie beim Erzeugen; bei den öffentlichen Quellen kommen sie vom
  Herausgeber (Rechnungs-XML, Klassenlabels, Span-Annotationen) und werden nur umgeformt.

## Erhebung und Aufbereitung

- Downloads über Commit-gepinnte URLs mit sha256 (`sources/pins.json`). Nur JSON, JSONL, CSV, Parquet und XML.
- XRechnung-XML wird ohne DOCTYPE/Entities geparst und als Rechnungstext gerendert (Anhang-Szenario).
- PII-Labels der Quellen werden auf eine gemeinsame Taxonomie abgebildet (`PII_LABEL_MAP` in `sources/convert.py`);
  nicht abbildbare Labels (z. B. Alter, Geschlecht, allgemeine Datumsangaben) entfallen.
- Felder werden nur bewertet, wenn der Gold-Wert tatsächlich im Text steht. Fehlt eine Angabe, ist das richtige
  Ergebnis „leer“.
- Deduplizierung und Splits siehe README (Abschnitt Benchmark).

## Bekannte Grenzen

- Die synthetischen Mails folgen Vorlagen. Trotz 80 Familien und Rauschen sind sie gleichförmiger als echte Post;
  Ergebnisse darauf sind eher eine Obergrenze.
- Die englischen Klassifikationsdaten (Bitext) sind kurze Chat-Anfragen, keine Mails.
- german-emails hat kaum Felder; dort zählt nur die Kategorie. Seine MIT-Lizenz steht nur im README-Text.
- PII-Korpora annotieren unterschiedlich fein (z. B. Straße und Ort getrennt oder zusammen). Der Maskierungs-Recall
  ist deshalb typunabhängig und robuster als die exakte Entitäts-F1.
- Anhänge als Bild/PDF (OCR-Szenario) sind nicht enthalten; Rechnungen liegen nur als Text vor.

## Nutzung

- train: Prompts und Schwellwerte entwickeln. dev: Varianten vergleichen. test: nur für Abschlusszahlen.
- Nicht zum Trainieren von Modellen gedacht, die außerhalb verwendet werden; einige Lizenzen (CDLA-Sharing,
  CC-BY) verlangen bei Weitergabe Namensnennung bzw. gleiche Lizenz.

## Weitergabe und Pflege

- Im Repo liegen nur Skripte, Manifeste und eine kleine eigene Stichprobe. Drittdaten werden lokal per Skript geladen.
- Ein neuer Datensatz braucht einen Registry-Eintrag mit Lizenzprüfung (siehe README, „Datensatz ergänzen“).
- Das Testset ist über `manifests/test.json` eingefroren; Änderungen daran nur bewusst mit `split --refreeze` und mit
  Begründung im Commit.
