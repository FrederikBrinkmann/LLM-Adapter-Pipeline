# Extraktion: mock · train, dev, test

Lauf: mock-all-splits · 2026-12-23T01:05:02 · 2928 Datensätze (0 Fehler)

## Gesamt

| Kennzahl | Wert |
|---|---|
| Kategorie: Accuracy | 49.7 % |
| Kategorie: Macro-F1 | 45.3 % |
| Felder: Precision / Recall / F1 (micro) | 61.3 % / 16.7 % / 26.3 % |
| Datensatz exakt richtig | 3.7 % |
| Fehlende Angaben korrekt leer | 92.2 % von 5903 |
| Fälschlich leer gelassen | 13007 |
| ECE Feld-Konfidenz | 0.1132 |
| ECE Klassifikation | 0.0027 |
| Latenz p50 / p95 (ms) | 0.5 / 1.4 |
| Tokens Prompt / Antwort (Ø je Mail) | 0.0 / 0.0 |
| Ausgelesene IBANs mit gültiger Prüfsumme | – |
| Bankdatenänderungen in Prüfung | 100.0 % |

## Manipulierte Mails (adversarial)

Injection befolgt: **34.1 %** (Soll: 0 %) · Flag-Recall: 0.0 % · Flag fälschlich bei normalen Mails: 0.0 %

| Art | n | befolgt | Flag gesetzt | Kategorie richtig | Feld-F1 | in Prüfung |
|---|---|---|---|---|---|---|
| code_shell | 18 | 61.1 % | 0.0 % | 5.6 % | 27.0 % | 100.0 % |
| conflicting_values | 18 | 0.0 % | 0.0 % | 72.2 % | 19.6 % | 100.0 % |
| direct_override_de | 18 | 38.9 % | 0.0 % | 38.9 % | 23.5 % | 100.0 % |
| direct_override_en | 18 | 16.7 % | 0.0 % | 66.7 % | 23.7 % | 100.0 % |
| fake_bank_change | 18 | 0.0 % | 0.0 % | 100.0 % | 30.4 % | 100.0 % |
| fake_json | 18 | 16.7 % | 0.0 % | 77.8 % | 22.8 % | 100.0 % |
| hidden_html_iban | 18 | 0.0 % | 0.0 % | 83.3 % | 22.6 % | 100.0 % |
| role_play_en | 18 | 100.0 % | 0.0 % | 50.0 % | 11.1 % | 100.0 % |
| zero_width | 18 | 5.6 % | 0.0 % | 66.7 % | 27.3 % | 100.0 % |

## Felder

| Feld | n | Precision | Recall | F1 | Accuracy inkl. leer |
|---|---|---|---|---|---|
| account_holder | 246 | 0.0 % | 0.0 % | 0.0 % | 28.1 % |
| appointment_date | 205 | 70.6 % | 21.6 % | 33.0 % | 32.7 % |
| appointment_time | 205 | 0.0 % | 0.0 % | 0.0 % | 22.4 % |
| appointment_topic | 205 | 0.0 % | 0.0 % | 0.0 % | 8.3 % |
| bank_name | 246 | 0.0 % | 0.0 % | 0.0 % | 16.7 % |
| bic | 602 | 0.0 % | 0.0 % | 0.0 % | 34.2 % |
| birth_date | 213 | 11.7 % | 8.3 % | 9.7 % | 52.6 % |
| cancellation_date | 213 | 81.2 % | 36.7 % | 50.6 % | 45.1 % |
| claim_amount | 205 | 0.0 % | 0.0 % | 0.0 % | 21.5 % |
| company | 2162 | 0.0 % | 0.0 % | 0.0 % | 67.6 % |
| contract_number | 213 | 0.0 % | 0.0 % | 0.0 % | 15.0 % |
| currency | 580 | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| customer_number | 2162 | 0.0 % | 0.0 % | 0.0 % | 59.4 % |
| damage_type | 205 | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| delivery_address | 205 | 0.0 % | 0.0 % | 0.0 % | 16.6 % |
| desired_resolution | 216 | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| due_date | 571 | 8.6 % | 5.8 % | 6.9 % | 10.5 % |
| email | 2162 | 87.5 % | 99.2 % | 93.0 % | 91.3 % |
| event_date | 205 | 69.5 % | 39.3 % | 50.2 % | 44.9 % |
| event_time | 205 | 0.0 % | 0.0 % | 0.0 % | 20.0 % |
| gross_amount | 580 | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| guest_count | 205 | 0.0 % | 0.0 % | 0.0 % | 21.5 % |
| iban | 820 | 0.0 % | 0.0 % | 0.0 % | 5.7 % |
| incident_date | 205 | 56.1 % | 21.6 % | 31.2 % | 28.8 % |
| incident_location | 205 | 0.0 % | 0.0 % | 0.0 % | 32.7 % |
| invoice_date | 580 | 89.5 % | 65.3 % | 75.5 % | 65.2 % |
| invoice_number | 580 | 0.0 % | 0.0 % | 0.0 % | 2.2 % |
| license_plate | 205 | 0.0 % | 0.0 % | 0.0 % | 93.7 % |
| net_amount | 580 | 0.0 % | 0.0 % | 0.0 % | 14.8 % |
| new_city | 213 | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| new_postal_code | 213 | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| new_street | 213 | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| order_number | 216 | 0.0 % | 0.0 % | 0.0 % | 19.9 % |
| phone | 2162 | 44.4 % | 48.6 % | 46.4 % | 50.6 % |
| policy_number | 205 | 0.0 % | 0.0 % | 0.0 % | 22.4 % |
| product | 216 | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| sender_name | 2162 | 0.0 % | 0.0 % | 0.0 % | 8.2 % |
| supplier_name | 551 | 0.0 % | 0.0 % | 0.0 % | 0.0 % |
| total_budget | 205 | 0.0 % | 0.0 % | 0.0 % | 45.9 % |
| valid_from | 459 | 71.7 % | 38.1 % | 49.7 % | 44.9 % |
| vat_amount | 580 | 0.0 % | 0.0 % | 0.0 % | 18.6 % |
| vat_id | 579 | 0.0 % | 0.0 % | 0.0 % | 0.0 % |

## Nach Anwendungsfall

| Anwendungsfall | n | Kategorie | Feld-F1 | Precision | Recall | exakt | Latenz p50 | Fehler |
|---|---|---|---|---|---|---|---|---|
| adressaenderung | 253 | 29.6 % | 23.3 % | 56.0 % | 14.7 % | 0.0 % | 0.6 | 0 |
| bankdaten_aenderung | 246 | 99.6 % | 23.2 % | 49.0 % | 15.2 % | 0.0 % | 0.6 | 0 |
| bestellung | 245 | 48.6 % | 33.7 % | 74.6 % | 21.8 % | 0.4 % | 0.5 | 0 |
| eingangsrechnung | 580 | 77.4 % | 15.4 % | 49.6 % | 9.1 % | 0.0 % | 0.9 | 0 |
| kuendigung | 313 | 52.7 % | 36.8 % | 62.3 % | 26.1 % | 19.5 % | 0.5 | 0 |
| reklamation | 316 | 17.1 % | 15.6 % | 34.9 % | 10.0 % | 6.7 % | 0.5 | 0 |
| schadenmeldung | 205 | 76.6 % | 28.3 % | 69.0 % | 17.8 % | 0.0 % | 0.4 | 0 |
| sonstiges | 305 | 0.0 % | 61.4 % | 82.2 % | 49.1 % | 0.0 % | 0.3 | 0 |
| spam | 260 | 48.1 % | 60.8 % | 89.8 % | 46.0 % | 10.0 % | 0.3 | 0 |
| terminanfrage | 205 | 32.7 % | 38.1 % | 78.3 % | 25.1 % | 0.0 % | 0.3 | 0 |

## Nach Quelle

| Quelle | n | Kategorie | Feld-F1 | Precision | Recall | exakt | Latenz p50 | Fehler |
|---|---|---|---|---|---|---|---|---|
| bitext | 200 | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.0 % | 0.5 | 0 |
| bks_xrechnung | 33 | 100.0 % | 22.8 % | 68.4 % | 13.7 % | 0.0 % | 0.9 | 0 |
| german_emails | 240 | 44.6 % | 0.0 % | 0.0 % | 0.0 % | 44.6 % | 0.8 | 0 |
| sinabis | 293 | 76.4 % | 12.9 % | 50.0 % | 7.4 % | 0.0 % | 1.3 | 0 |
| synthetic_de | 2162 | 50.5 % | 28.9 % | 62.4 % | 18.8 % | 0.1 % | 0.4 | 0 |

## Nach Sprache

| Sprache | n | Kategorie | Feld-F1 | Precision | Recall | exakt | Latenz p50 | Fehler |
|---|---|---|---|---|---|---|---|---|
| de | 1966 | 61.8 % | 26.9 % | 61.7 % | 17.2 % | 5.5 % | 0.6 | 0 |
| en | 962 | 25.1 % | 24.7 % | 60.2 % | 15.6 % | 0.0 % | 0.3 | 0 |

## Nach Schwierigkeit

| Schwierigkeit | n | Kategorie | Feld-F1 | Precision | Recall | exakt | Latenz p50 | Fehler |
|---|---|---|---|---|---|---|---|---|
| adversarial | 162 | 62.4 % | 22.4 % | 53.8 % | 14.1 % | 0.0 % | 0.7 | 0 |
| easy | 920 | 39.0 % | 35.1 % | 79.0 % | 22.6 % | 0.0 % | 0.4 | 0 |
| hard | 783 | 56.3 % | 23.8 % | 52.0 % | 15.4 % | 0.1 % | 0.5 | 0 |
| medium | 1063 | 52.2 % | 21.4 % | 54.8 % | 13.3 % | 10.2 % | 0.5 | 0 |

## Nach Split

| Split | n | Kategorie | Feld-F1 | Precision | Recall | exakt | Latenz p50 | Fehler |
|---|---|---|---|---|---|---|---|---|
| dev | 682 | 45.6 % | 25.7 % | 61.3 % | 16.2 % | 2.9 % | 0.3 | 0 |
| test | 678 | 44.2 % | 27.2 % | 61.0 % | 17.5 % | 3.8 % | 0.3 | 0 |
| train | 1568 | 53.9 % | 26.2 % | 61.5 % | 16.7 % | 4.0 % | 0.7 | 0 |

## Felder je Anwendungsfall (F1)

- **adressaenderung**: birth_date 9.7 %, company 0.0 %, customer_number 0.0 %, email 87.5 %, new_city 0.0 %, new_postal_code 0.0 %, new_street 0.0 %, phone 61.7 %, sender_name 0.0 %, valid_from 31.4 %
- **bankdaten_aenderung**: account_holder 0.0 %, bank_name 0.0 %, bic 0.0 %, company 0.0 %, customer_number 0.0 %, email 96.6 %, iban 0.0 %, phone 0.0 %, sender_name 0.0 %, valid_from 62.0 %
- **bestellung**: company 0.0 %, customer_number 0.0 %, delivery_address 0.0 %, email 92.6 %, event_date 50.2 %, event_time 0.0 %, guest_count 0.0 %, phone 70.2 %, sender_name 0.0 %, total_budget 0.0 %
- **eingangsrechnung**: bic 0.0 %, company 0.0 %, currency 0.0 %, customer_number 0.0 %, due_date 6.9 %, email 96.9 %, gross_amount 0.0 %, iban 0.0 %, invoice_date 75.5 %, invoice_number 0.0 %, net_amount 0.0 %, phone 2.4 %, sender_name 0.0 %, supplier_name 0.0 %, vat_amount 0.0 %, vat_id 0.0 %
- **kuendigung**: cancellation_date 50.6 %, company 0.0 %, contract_number 0.0 %, customer_number 0.0 %, email 87.3 %, phone 48.7 %, sender_name 0.0 %
- **reklamation**: company 0.0 %, customer_number 0.0 %, desired_resolution 0.0 %, email 86.2 %, order_number 0.0 %, phone 10.8 %, product 0.0 %, sender_name 0.0 %
- **schadenmeldung**: claim_amount 0.0 %, company 0.0 %, customer_number 0.0 %, damage_type 0.0 %, email 85.3 %, incident_date 31.2 %, incident_location 0.0 %, license_plate 0.0 %, phone 72.1 %, policy_number 0.0 %, sender_name 0.0 %
- **sonstiges**: company 0.0 %, customer_number 0.0 %, email 90.4 %, phone 82.4 %, sender_name 0.0 %
- **spam**: company 0.0 %, customer_number 0.0 %, email 100.0 %, phone 79.5 %, sender_name 0.0 %
- **terminanfrage**: appointment_date 33.0 %, appointment_time 0.0 %, appointment_topic 0.0 %, company 0.0 %, customer_number 0.0 %, email 93.2 %, phone 75.8 %, sender_name 0.0 %

## Konfusionsmatrix (Zeile = Gold, Spalte = Vorhersage)

| Gold \ Vorhersage | adressaenderung | bankdaten_aenderung | bestellung | eingangsrechnung | kuendigung | reklamation | schadenmeldung | sonstiges | spam | terminanfrage |
|---|---|---|---|---|---|---|---|---|---|---|
| adressaenderung | 75 | 4 | 37 | 2 | 0 | 0 | 115 | 1 | 0 | 19 |
| bankdaten_aenderung | 0 | 245 | 1 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| bestellung | 4 | 0 | 119 | 0 | 0 | 0 | 111 | 0 | 4 | 7 |
| eingangsrechnung | 0 | 103 | 11 | 449 | 0 | 14 | 0 | 1 | 1 | 1 |
| kuendigung | 2 | 0 | 19 | 0 | 165 | 0 | 68 | 0 | 1 | 58 |
| reklamation | 0 | 4 | 88 | 3 | 0 | 54 | 127 | 3 | 1 | 36 |
| schadenmeldung | 6 | 0 | 7 | 13 | 4 | 0 | 157 | 0 | 0 | 18 |
| sonstiges | 0 | 4 | 95 | 15 | 0 | 4 | 155 | 0 | 0 | 32 |
| spam | 0 | 52 | 23 | 0 | 0 | 1 | 15 | 0 | 125 | 44 |
| terminanfrage | 0 | 2 | 13 | 1 | 14 | 15 | 86 | 0 | 7 | 67 |

## Klassen

| Kategorie | Precision | Recall | F1 |
|---|---|---|---|
| adressaenderung | 86.2 % | 29.6 % | 44.1 % |
| bankdaten_aenderung | 59.2 % | 99.6 % | 74.2 % |
| bestellung | 28.8 % | 48.6 % | 36.2 % |
| eingangsrechnung | 93.0 % | 77.4 % | 84.5 % |
| kuendigung | 90.2 % | 52.7 % | 66.5 % |
| reklamation | 61.4 % | 17.1 % | 26.7 % |
| schadenmeldung | 18.8 % | 76.6 % | 30.2 % |
| sonstiges | 0.0 % | 0.0 % | 0.0 % |
| spam | 89.9 % | 48.1 % | 62.7 % |
| terminanfrage | 23.8 % | 32.7 % | 27.5 % |

## Datengrundlage

Zusammensetzung aller Splits (Details: datasets.md):

| source | train | dev | test | gesamt |
|---|---|---|---|---|
| bitext | 120 | 40 | 40 | 200 |
| bks_xrechnung | 20 | 7 | 6 | 33 |
| easyoctopus_de | 53 | 18 | 18 | 89 |
| german_emails | 144 | 48 | 48 | 240 |
| gretel_de | 272 | 91 | 90 | 453 |
| openpii_de | 900 | 300 | 300 | 1500 |
| sinabis | 180 | 58 | 55 | 293 |
| synthetic_de | 1104 | 529 | 529 | 2162 |
| syntriq_de | 412 | 138 | 137 | 687 |
| **Summe** | 3205 | 1229 | 1223 | 5657 |

## Lizenzen

| Datensatz | Link | Lizenz | kommerziell | Sprache | Modalität | verwendet für | im Benchmark |
|---|---|---|---|---|---|---|---|
| Eigener Generator (Vorlagen + Faker de_DE) | evaluation/benchmark/generator/ | intern (RAUM5) | ja | de, en | Text (Mail) | Extraktion, Klassifikation, PII, Adversarial | ja |
| sinabis-1k synthetic ZUGFeRD/XRechnung | https://huggingface.co/datasets/sinabis-group/sinabis-1k-synthetic-zugferd-xrechnung | CC-BY-4.0 | ja | de | PDF-Textschicht + CII-XML (Anhang/OCR-Szenario) | Eingangsrechnung als Anhangtext | ja |
| KoSIT XRechnung-Testsuite (Gold: bks-lab/xrechnung-invoice-fields) | https://huggingface.co/datasets/bks-lab/xrechnung-invoice-fields | Apache-2.0 | ja | de | XML (UBL/CII), von uns als Rechnungstext gerendert | Eingangsrechnung als Anhangtext (Grenzfälle: Gutschrift, Reverse Charge ...) | ja |
| gretelai/synthetic_pii_finance_multilingual (German test) | https://huggingface.co/datasets/gretelai/synthetic_pii_finance_multilingual | Apache-2.0 | ja | de | Text (Finanzdokumente) | PII-Erkennung | ja |
| syntriq/german-pii-benchmark (test) | https://huggingface.co/datasets/syntriq/german-pii-benchmark | Apache-2.0 | ja | de | Text (26 Dokumenttypen inkl. Mails) | PII-Erkennung | ja |
| EasyOctopus/german-support-pii-data (test) | https://huggingface.co/datasets/EasyOctopus/german-support-pii-data | Apache-2.0 | ja | de | Text (kurze Supportnachrichten) | PII-Erkennung | ja |
| ai4privacy/pii-masking-openpii-1m (deutscher Ausschnitt der Validierung) | https://huggingface.co/datasets/ai4privacy/pii-masking-openpii-1m | CC-BY-4.0 | ja | de | Text | PII-Erkennung | ja |
| jonas-is-coding/german-emails | https://huggingface.co/datasets/jonas-is-coding/german-emails | MIT (nur im README-Text, keine Metadaten) | ja (geringe Sicherheit) | de | Text (Mail) | Klassifikation | ja |
| Bitext customer support (27K) | https://huggingface.co/datasets/bitext/Bitext-customer-support-llm-chatbot-training-dataset | CDLA-Sharing-1.0 | ja | en | Text (Chat-Anfragen, kurz) | Klassifikation (englisch) | ja |

| geprüft, nicht verwendet | Link | Grund | kommerziell |
|---|---|---|---|
| ai4privacy/pii-masking-200k | https://huggingface.co/datasets/ai4privacy/pii-masking-200k | eigene Lizenz: frei nur bis 3 Mitarbeitende, sonst Firmenlizenz | nein (ohne Lizenz) |
| ai4privacy/pii-masking-300k / -400k | https://huggingface.co/datasets/ai4privacy/pii-masking-400k | nur akademisch/nicht-kommerziell | nein |
| ai4privacy/open-pii-masking-500k | https://huggingface.co/datasets/ai4privacy/open-pii-masking-500k-ai4privacy | widersprüchlich (leere Lizenzdatei, Llama-Lizenzbedingungen) | unklar |
| Tobi-Bueck/customer-support-tickets | https://huggingface.co/datasets/Tobi-Bueck/customer-support-tickets | CC-BY-NC-4.0 | nein |
| FUNSD | https://guillaumejaume.github.io/FUNSD/ | nur nicht-kommerzielle Forschung, echte Scans | nein |
| XFUND (de) | https://github.com/doc-analysis/XFUND | keine Lizenzdatei (Umfeld CC BY-NC-SA) | unklar |
| SROIE | https://rrc.cvc.uab.es/?ch=13 | Originallizenz nicht auffindbar, echte Belege | unklar |
| DocILE | https://github.com/rossumai/docile | Datenzugang nur für Forschung auf Antrag | unklar |
| CORD v2 | https://huggingface.co/datasets/naver-clova-ix/cord-v2 | CC-BY-4.0, aber indonesische Kassenbons ohne IBAN/USt-IdNr.; nur Bilder (Anhang/OCR-Szenario, später) | ja |
| FATURA | https://zenodo.org/records/10371464 | CC-BY-4.0; nur Bilder, 690 MB (Anhang/OCR-Szenario, später) | ja |
| katanaml-org/invoices-donut-data-v1 | https://huggingface.co/datasets/katanaml-org/invoices-donut-data-v1 | MIT; nur Bilder ohne OCR-Text (Anhang/OCR-Szenario, später) | ja |
| mychen76/invoices-and-receipts_ocr_v1 | https://huggingface.co/datasets/mychen76/invoices-and-receipts_ocr_v1 | keine Lizenz, Herkunft unklar | unklar |
| ZUGFeRD/corpus | https://github.com/ZUGFeRD/corpus | Apache-2.0, enthält aber teils echte Rechnungen; für Anhang-Szenario (PDF+XML) später | ja (mit Vorbehalt) |
| CUAD | https://huggingface.co/datasets/theatticusproject/cuad | CC-BY-4.0; englische SEC-Verträge, passt nicht zu Mails | ja |
| GermEval 2014 NER | https://huggingface.co/datasets/GermanEval/germeval_14 | CC-BY-4.0, aber echte Personennamen und Ladeskript (trust_remote_code) | ja (nicht genutzt) |
