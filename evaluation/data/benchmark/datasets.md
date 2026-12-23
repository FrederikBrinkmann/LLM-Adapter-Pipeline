# Benchmark-Datensätze: Zusammensetzung und Lizenzen

Datensätze nach Deduplizierung: 5657 (exakte Duplikate entfernt: 95)

Manifest-Prüfsummen (sha256 über ID + Datensatz-Hash): train: `7f9467133b66f969…`, dev: `960ec49615cfaf1f…`, test: `e300b67993216d8f…`

## Nach track

| track | train | dev | test | gesamt |
|---|---|---|---|---|
| extraction | 1568 | 682 | 678 | 2928 |
| pii | 2741 | 1076 | 1074 | 4891 |
| **Summe** | 4309 | 1758 | 1752 | 7819 |

## Nach source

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

## Nach use_case

| use_case | train | dev | test | gesamt |
|---|---|---|---|---|
| adressaenderung | 131 | 61 | 61 | 253 |
| bankdaten_aenderung | 128 | 59 | 59 | 246 |
| bestellung | 127 | 59 | 59 | 245 |
| eingangsrechnung | 336 | 124 | 120 | 580 |
| kuendigung | 167 | 73 | 73 | 313 |
| pii_only | 1637 | 547 | 545 | 2729 |
| reklamation | 172 | 72 | 72 | 316 |
| schadenmeldung | 105 | 50 | 50 | 205 |
| sonstiges | 163 | 71 | 71 | 305 |
| spam | 136 | 62 | 62 | 260 |
| terminanfrage | 103 | 51 | 51 | 205 |
| **Summe** | 3205 | 1229 | 1223 | 5657 |

## Nach language

| language | train | dev | test | gesamt |
|---|---|---|---|---|
| de | 2831 | 935 | 929 | 4695 |
| en | 374 | 294 | 294 | 962 |
| **Summe** | 3205 | 1229 | 1223 | 5657 |

## Nach difficulty

| difficulty | train | dev | test | gesamt |
|---|---|---|---|---|
| adversarial | 104 | 29 | 29 | 162 |
| easy | 480 | 220 | 220 | 920 |
| hard | 389 | 197 | 197 | 783 |
| medium | 2232 | 783 | 777 | 3792 |
| **Summe** | 3205 | 1229 | 1223 | 5657 |

## Quellen und Lizenzen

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
