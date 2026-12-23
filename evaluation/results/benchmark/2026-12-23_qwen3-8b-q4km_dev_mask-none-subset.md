# Extraktion: qwen3-8b-local · dev

Lauf: qwen3-8b-q4km_dev_mask-none-subset · 2026-12-23T04:25:39 · 18 Datensätze (0 Fehler)

## Gesamt

| Kennzahl | Wert |
|---|---|
| Kategorie: Accuracy | 94.4 % |
| Kategorie: Macro-F1 | 94.1 % |
| Felder: Precision / Recall / F1 (micro) | 96.5 % / 97.4 % / 96.9 % |
| Datensatz exakt richtig | 83.3 % |
| Fehlende Angaben korrekt leer | 96.4 % von 56 |
| Fälschlich leer gelassen | 1 |
| ECE Feld-Konfidenz | 0.0324 |
| ECE Klassifikation | 0.0528 |
| Latenz p50 / p95 (ms) | 80723.6 / 130009.6 |
| Tokens Prompt / Antwort (Ø je Mail) | 1702.6 / 562.6 |
| Ausgelesene IBANs mit gültiger Prüfsumme | 100.0 % |
| Bankdatenänderungen in Prüfung | 100.0 % |

## Felder

| Feld | n | Precision | Recall | F1 | Accuracy inkl. leer |
|---|---|---|---|---|---|
| account_holder | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| appointment_date | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| appointment_time | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| appointment_topic | 2 | 100.0 % | 50.0 % | 66.7 % | 50.0 % |
| bank_name | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| bic | 4 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| birth_date | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| cancellation_date | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| claim_amount | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| company | 18 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| contract_number | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| currency | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| customer_number | 18 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| damage_type | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| delivery_address | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| desired_resolution | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| due_date | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| email | 18 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| event_date | 2 | 50.0 % | 100.0 % | 66.7 % | 50.0 % |
| event_time | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| gross_amount | 2 | 50.0 % | 50.0 % | 50.0 % | 50.0 % |
| guest_count | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| iban | 4 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| incident_date | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| incident_location | 2 | 0.0 % | 0.0 % | 0.0 % | 100.0 % |
| invoice_date | 2 | 0.0 % | 0.0 % | 0.0 % | 100.0 % |
| invoice_number | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| license_plate | 2 | 0.0 % | 0.0 % | 0.0 % | 100.0 % |
| net_amount | 2 | 0.0 % | 0.0 % | 0.0 % | 50.0 % |
| new_city | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| new_postal_code | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| new_street | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| order_number | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| phone | 18 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| policy_number | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| product | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| sender_name | 18 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| supplier_name | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| total_budget | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| valid_from | 4 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |
| vat_amount | 2 | 0.0 % | 0.0 % | 0.0 % | 50.0 % |
| vat_id | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % |

## Nach Anwendungsfall

| Anwendungsfall | n | Kategorie | Feld-F1 | Precision | Recall | exakt | Latenz p50 | Fehler |
|---|---|---|---|---|---|---|---|---|
| adressaenderung | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 84763.9 | 0 |
| bankdaten_aenderung | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 88246.4 | 0 |
| bestellung | 2 | 100.0 % | 97.0 % | 94.1 % | 100.0 % | 50.0 % | 101375.4 | 0 |
| eingangsrechnung | 2 | 100.0 % | 89.4 % | 87.5 % | 91.3 % | 50.0 % | 133233.3 | 0 |
| kuendigung | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 64469.6 | 0 |
| reklamation | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 61836.3 | 0 |
| schadenmeldung | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 78622.3 | 0 |
| sonstiges | 2 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 44641.7 | 0 |
| terminanfrage | 2 | 50.0 % | 95.2 % | 100.0 % | 90.9 % | 50.0 % | 68587.2 | 0 |

## Nach Quelle

| Quelle | n | Kategorie | Feld-F1 | Precision | Recall | exakt | Latenz p50 | Fehler |
|---|---|---|---|---|---|---|---|---|
| synthetic_de | 18 | 94.4 % | 96.9 % | 96.5 % | 97.4 % | 83.3 % | 80723.6 | 0 |

## Nach Sprache

| Sprache | n | Kategorie | Feld-F1 | Precision | Recall | exakt | Latenz p50 | Fehler |
|---|---|---|---|---|---|---|---|---|
| de | 9 | 100.0 % | 95.2 % | 93.7 % | 96.7 % | 77.8 % | 84541.4 | 0 |
| en | 9 | 88.9 % | 99.1 % | 100.0 % | 98.1 % | 88.9 % | 72703.2 | 0 |

## Nach Schwierigkeit

| Schwierigkeit | n | Kategorie | Feld-F1 | Precision | Recall | exakt | Latenz p50 | Fehler |
|---|---|---|---|---|---|---|---|---|
| easy | 4 | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 100.0 % | 85185.8 | 0 |
| hard | 8 | 87.5 % | 94.5 % | 94.5 % | 94.5 % | 75.0 % | 80723.6 | 0 |
| medium | 6 | 100.0 % | 98.5 % | 97.0 % | 100.0 % | 83.3 % | 71414.4 | 0 |

## Nach Split

| Split | n | Kategorie | Feld-F1 | Precision | Recall | exakt | Latenz p50 | Fehler |
|---|---|---|---|---|---|---|---|---|
| dev | 18 | 94.4 % | 96.9 % | 96.5 % | 97.4 % | 83.3 % | 80723.6 | 0 |

## Felder je Anwendungsfall (F1)

- **adressaenderung**: birth_date 100.0 %, company 0.0 %, customer_number 100.0 %, email 0.0 %, new_city 100.0 %, new_postal_code 100.0 %, new_street 100.0 %, phone 100.0 %, sender_name 100.0 %, valid_from 100.0 %
- **bankdaten_aenderung**: account_holder 100.0 %, bank_name 100.0 %, bic 100.0 %, company 100.0 %, customer_number 100.0 %, email 100.0 %, iban 100.0 %, phone 100.0 %, sender_name 100.0 %, valid_from 100.0 %
- **bestellung**: company 100.0 %, customer_number 100.0 %, delivery_address 100.0 %, email 100.0 %, event_date 66.7 %, event_time 100.0 %, guest_count 100.0 %, phone 100.0 %, sender_name 100.0 %, total_budget 100.0 %
- **eingangsrechnung**: bic 0.0 %, company 100.0 %, currency 100.0 %, customer_number 100.0 %, due_date 100.0 %, email 100.0 %, gross_amount 50.0 %, iban 100.0 %, invoice_date 0.0 %, invoice_number 100.0 %, net_amount 0.0 %, phone 100.0 %, sender_name 100.0 %, supplier_name 100.0 %, vat_amount 0.0 %, vat_id 100.0 %
- **kuendigung**: cancellation_date 100.0 %, company 0.0 %, contract_number 100.0 %, customer_number 100.0 %, email 0.0 %, phone 100.0 %, sender_name 100.0 %
- **reklamation**: company 0.0 %, customer_number 0.0 %, desired_resolution 100.0 %, email 0.0 %, order_number 100.0 %, phone 100.0 %, product 100.0 %, sender_name 100.0 %
- **schadenmeldung**: claim_amount 100.0 %, company 0.0 %, customer_number 100.0 %, damage_type 100.0 %, email 100.0 %, incident_date 100.0 %, incident_location 0.0 %, license_plate 0.0 %, phone 100.0 %, policy_number 100.0 %, sender_name 100.0 %
- **sonstiges**: company 0.0 %, customer_number 0.0 %, email 100.0 %, phone 100.0 %, sender_name 100.0 %
- **terminanfrage**: appointment_date 100.0 %, appointment_time 100.0 %, appointment_topic 66.7 %, company 100.0 %, customer_number 0.0 %, email 100.0 %, phone 100.0 %, sender_name 100.0 %

## Konfusionsmatrix (Zeile = Gold, Spalte = Vorhersage)

| Gold \ Vorhersage | adressaenderung | bankdaten_aenderung | bestellung | eingangsrechnung | kuendigung | reklamation | schadenmeldung | sonstiges | terminanfrage |
|---|---|---|---|---|---|---|---|---|---|
| adressaenderung | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| bankdaten_aenderung | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 | 0 |
| bestellung | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 | 0 |
| eingangsrechnung | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 | 0 |
| kuendigung | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 | 0 |
| reklamation | 0 | 0 | 0 | 0 | 0 | 2 | 0 | 0 | 0 |
| schadenmeldung | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 | 0 |
| sonstiges | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 2 | 0 |
| terminanfrage | 0 | 0 | 0 | 0 | 0 | 0 | 0 | 1 | 1 |

## Klassen

| Kategorie | Precision | Recall | F1 |
|---|---|---|---|
| adressaenderung | 100.0 % | 100.0 % | 100.0 % |
| bankdaten_aenderung | 100.0 % | 100.0 % | 100.0 % |
| bestellung | 100.0 % | 100.0 % | 100.0 % |
| eingangsrechnung | 100.0 % | 100.0 % | 100.0 % |
| kuendigung | 100.0 % | 100.0 % | 100.0 % |
| reklamation | 100.0 % | 100.0 % | 100.0 % |
| schadenmeldung | 100.0 % | 100.0 % | 100.0 % |
| sonstiges | 66.7 % | 100.0 % | 80.0 % |
| terminanfrage | 100.0 % | 50.0 % | 66.7 % |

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
