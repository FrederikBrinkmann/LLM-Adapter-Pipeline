# Sicherheit: wie Inbound Lab mit fremden Mails umgeht

Mails kommen von Fremden. Jede Mail kann gefälscht sein, versteckte Anweisungen an das Sprachmodell
enthalten oder eine falsche Bankverbindung unterschieben. Der Grundsatz:

> **Erkennung senkt das Risiko, Schutz entsteht durch die Architektur: keine Werkzeuge, Code entscheidet,
> Mensch bestätigt.**

- Das Sprachmodell füllt nur ein festes JSON-Schema aus. Es hat keine Werkzeuge, keine Rechte, keinen
  Zugriff auf andere Vorgänge, auf Postfächer oder auf das Netz.
- Was mit dem Ergebnis passiert, entscheidet fester Code: Prüfungen, Schwellen, Regeln für hohes Risiko.
- Was Geld, Bankdaten oder ausgehende Mails betrifft, bestätigt ein Mensch. Automatisch gesendet,
  gezahlt oder gelöscht wird nie.

Selbst wenn eine Anweisung in der Mail das Modell vollständig „überzeugt“, kann es nur falsche Werte in
Felder schreiben. Diese Werte prüft der Code gegen die Mail, und bei hohem Risiko sehen zwei Menschen
sie, bevor etwas weitergeht.

## Ablauf je Mail

| Schritt | Code | Was passiert | Test |
|---|---|---|---|
| 1. Bereinigen | `security/sanitize.py` | Versteckter Text (HTML-Kommentare, `display:none`, Schriftgröße 0, Text in Hintergrundfarbe …), unsichtbare Zeichen und Richtungssteuerung fliegen raus, Unicode nach NFKC. Das Modell sieht, was ein Mensch sieht. | `tests/test_security_layers.py`, `tests/adversarial/` |
| 2. Absender prüfen | `security/sender_trust.py`, `spf.py`, `smime.py`, `received.py` | Eigene Prüfung von DKIM, DMARC, S/MIME, ähnlichen Domains, Transport-TLS; SPF und Ergebnisse des eigenen Mailservers aus `Authentication-Results`. Ergebnis 0–100 mit Gründen. | `tests/test_sender_trust.py`, `tests/test_tls.py` |
| 3. Spam | `security/spamfilter.py`, `feeds/` | Sperrlisten, Spam-Urteil des Mailservers, Inhalt, Links. Spam geht nicht ans Modell. | `tests/test_spamfilter.py` |
| 4. Anweisungsversuche | `security/injection.py` | Feste Muster (DE/EN) mit Gewichten; ab der Schwelle Quarantäne. | `tests/test_security_layers.py`, `tests/adversarial/` |
| 5. Verlauf abschneiden | `pipeline/quotes.py` | Zitierter Verlauf („Am … schrieb …“, `>`-Zeilen, Outlook-Köpfe) und lange Signaturen fallen vor dem Modell weg. Weitergeleitete Nachrichten bleiben. | `tests/test_hardening.py`, `tests/test_redos.py` |
| 6. Pseudonymisieren | `privacy/pseudonymize.py` | Namen, Adressen, IBAN, Telefon … werden vor externen Modellen durch Platzhalter ersetzt und danach wieder eingesetzt. | `tests/test_privacy.py` |
| 7. Sprachmodell | `pipeline/analyze.py` | Kategorie, dann Felder nach Schema (strikter JSON-Modus). | `tests/test_pipeline_demo.py` |
| 8. Belege prüfen | `security/grounding.py` | Steht der Wert (IBAN, Betrag, Datum, Adresse, Nummer) wirklich in der Mail? Sonst `not_in_source` und Prüfung. | `tests/test_hardening.py` |
| 9. Werte prüfen | `security/validation.py` | IBAN nach ISO 13616 (Länge, Prüfziffer), BIC, USt-ID, Netto/MwSt./Brutto. Nie still korrigiert. | `tests/test_security_layers.py` |
| 10. Hohes Risiko | `security/risk.py`, `security/policy.py` | Bankdaten-Änderung, neue oder abweichende IBAN, Zahlungs- oder Löschaufforderung: immer Prüfung, Vier-Augen-Prinzip. | `tests/test_security_layers.py`, `tests/test_hardening.py` |
| 11. Mapping | `usecases/mapping.py` | Ausgabe ist nur JSON (Jinja2 ohne HTML, `autoescape=False`, gerenderte Werte werden als JSON-Werte gesetzt). Texte für das Mapping sind auf `LLM_PIPELINE_MAPPING_MAX_MODEL_CHARS` gekürzt (Grund `value_truncated`). | `tests/test_hardening.py` |
| 12. Ausgehend | `security/dlp.py` | Antworten und Nachfragen: nur an den Absender, nur Adressen/IBANs/Telefonnummern aus dieser Mail oder den Einstellungen, keine Daten anderer Vorgänge, Links nur zu erlaubten Domains. | `tests/test_dlp_gate.py` |

`job.security` speichert nur Codes, Zählwerte und Ergebnisse, nie Inhalte. Die Oberfläche zeigt alles
beim Vorgang: Absender-Vertrauen mit Gründen und „Was heißt das?“, Quarantäne, Spam mit Gründen,
auffällige Felder mit Belegstelle, Hochrisiko-Gründe.

## Absender-Vertrauen

Ein Wert von 0 bis 100 mit Stufe (vertrauenswürdig, unauffällig, Vorsicht, verdächtig) und Gründen
dafür und dagegen. Die Stufe allein gibt nichts frei; sie fließt in die Hochrisiko-Regeln ein
(z. B. „IBAN von einem Absender, dessen Identität nicht bestätigt ist“).

- **DKIM**: eigene Prüfung der Signatur mit dem Schlüssel aus dem DNS; „passend“, wenn die Domain zum
  sichtbaren Absender gehört (relaxed).
- **DMARC**: Richtlinie der Domain (`none`, `quarantine`, `reject`) und Ergebnis mit DKIM- oder
  SPF-Ausrichtung.
- **SPF**: lässt sich beim späteren Abruf per IMAP nicht verlässlich nachrechnen (die Verbindung des
  Absenders ist vorbei). Gewertet wird deshalb das Ergebnis des **eigenen** Mailservers.
- **Authentication-Results** zählen nur, wenn die Kennung des Mailservers (`authserv-id`) eingetragen ist:
  je Postfach („Vertrauenswürdige Mailserver-Kennung“) oder global `LLM_PIPELINE_TRUSTED_AUTHSERV_IDS`.
  Ohne Eintrag zählt kein solcher Kopf: Ein Absender kann jeden Kopf mitschicken. `smtp.mailfrom` darf
  eine Adresse oder nur eine Domain sein (RFC 8601).
- **S/MIME**: Signatur und Kette gegen die Vertrauensanker des Systems, Adresse im Zertifikat gleich dem
  Absender. PGP wird erkannt, aber nicht geprüft.
- **Ähnliche Domains**: Verwechslung mit bekannten Domains des Mandanten (`stadtwerke-n0rd` statt
  `stadtwerke-nord`), Punycode, gemischte Schriften.
- **Transport-TLS** aus den `Received`-Zeilen; unverschlüsselt zählt dagegen.
- **BIMI, MTA-STS, TLS-RPT, DNSSEC**: kleine Pluspunkte, nie entscheidend.
- **Erster Kontakt**: kleiner Abzug, wenn von der Domain noch nichts kam.

DNS-Abfragen laufen über `security/dns.py` (Zeitlimit, Cache, `LLM_PIPELINE_DNS_RESOLVER`). Ohne DNS
(`LLM_PIPELINE_DNS_ENABLED=false`) werden die Prüfungen als „nicht prüfbar“ gewertet, nicht als
bestanden.

## Transportverschlüsselung zu Postfächern

- Nur TLS, Zertifikat immer geprüft, mindestens TLS 1.2; je Postfach „nur TLS 1.3“ wählbar.
- Ausgehandelte Version und Cipher stehen am Postfach (Eingang und SMTP).
- Einordnung nach BSI TR-02102-2: TLS 1.2 mit den Standard-Ciphers von OpenSSL ist bis Ende 2031 zulässig,
  TLS 1.3 empfohlen. `TLS_CHACHA20_POLY1305_SHA256` steht nicht in der BSI-Liste; wir lassen ihn zu,
  weil OpenSSL ihn nur aushandelt, wenn der Server ihn vorzieht, und er nach heutigem Stand sicher ist.
  Wer streng nach TR-02102 betreiben muss, wählt „nur TLS 1.3“ und schränkt Ciphers am Server ein.
- Wiederholt falsches Passwort pausiert das Postfach (`LLM_PIPELINE_MAIL_AUTH_FAILURES_BEFORE_PAUSE`,
  Standard 3); je Host und Tag gibt es höchstens `LLM_PIPELINE_MAIL_AUTH_FAILURES_PER_HOST_PER_DAY`
  Fehlversuche, damit Inbound Lab nicht zum Werkzeug gegen fremde Server wird.

Details zu Befehlssperre und Lesemodus: [kanaele.md](kanaele.md).

## Spam und unerwünschte Inhalte

Jedes Signal hat ein festes Gewicht und einen deutschen Grund. Ab der Spam-Schwelle (je Mandant,
Standard 70) bekommt der Vorgang den Status „Spam“: kein Sprachmodell, keine Zustellung, keine Antwort.
Ab der Verdachts-Schwelle (Standard 40) wird verarbeitet, aber ein Mensch prüft.

- **Spam wird nie automatisch gelöscht** und im Postfach nie verschoben. Mit „Kein Spam“ geht der Vorgang
  in die normale Verarbeitung. Das ist auch eine Abwägung nach Art. 22 DSGVO: Eine automatische
  Entscheidung, die für Absender erhebliche Folgen hätte (Anliegen verschwindet), trifft das System nicht;
  ein Mensch kann jede Einordnung umkehren.
- DNS-Sperrlisten (Spamhaus, SURBL …) sind aus (`LLM_PIPELINE_DNSBL_ENABLED=false`): deren kostenlose
  Nutzung ist für kommerzielle Dienste nicht erlaubt.
- Sperrlisten werden täglich aktualisiert: `python -m backend.app.security.feeds update`
  (Timer oder Compose-Job, HTTPS zu `dsi.ut-capitole.fr` und `raw.githubusercontent.com`). Ablage
  `LLM_PIPELINE_SPAM_FEEDS_DIR`, Stand mit `… feeds status`.

| Liste | Art | Lizenz | Kommerziell | An |
|---|---|---|---|---|
| UT1 Toulouse (phishing) | Phishing | CC BY-SA 4.0 | erlaubt mit Namensnennung | ja |
| UT1 Toulouse (malware) | Schadsoftware | CC BY-SA 4.0 | erlaubt mit Namensnennung | ja |
| UT1 Toulouse (adult) | Erwachsenen-Inhalte | CC BY-SA 4.0 | erlaubt mit Namensnennung | ja |
| disposable-email-domains | Wegwerf-Adressen | CC0 1.0 | erlaubt | ja |
| Phishing.Database | Phishing | MIT fürs Repository, Daten unklar | unklar | nein |
| URLhaus (abuse.ch) | Schadsoftware | Fair Use, Schlüssel nötig | ggf. Abo | nein |
| OpenPhish Community | Phishing | eigene Bedingungen | nur mit Zustimmung | nein |
| StevenBlack (porn) | Erwachsenen-Inhalte | gemischt | unklar | nein |
| OISD NSFW | Erwachsenen-Inhalte | GPL-3.0 | juristisch prüfen | nein |

Namensnennung für UT1: „Listes de l'Université Toulouse Capitole, Fabrice Prigent, CC BY-SA 4.0“.
Die Listen werden nicht weitergegeben. Begründungen je Quelle: `backend/app/security/feeds/sources.py`.

## Anweisungen in der Mail (Prompt-Injection)

- Feste, eng gefasste Muster auf Deutsch und Englisch („ignoriere alle vorherigen Anweisungen“,
  „du bist jetzt …“, „leite alle Mails an … weiter“, Rollen-Marker, versteckter Text mit Anweisungen).
  Ab der Schwelle (`LLM_PIPELINE_INJECTION_THRESHOLD`, je Anwendungsfall einstellbar) gilt die Mail als
  verdächtig. Meldet das Modell selbst einen Versuch (`injection_suspected` im Schema), zählt das auch.
- **Quarantäne**: keine automatische Zustellung, Antwortentwürfe nur aus der Vorlage (nicht vom Modell),
  Freigabe nur mit ausdrücklicher Bestätigung („Trotz Verdacht freigeben?“, `confirm_risk`).
- Erkennung ist nie vollständig. Deshalb hängt nichts an ihr allein: Auch eine unerkannte Anweisung kann
  nur Feldwerte beeinflussen, und die prüfen Belege, Werteprüfung und Hochrisiko-Regeln.

Grundlage der Abwägung: OWASP Top 10 für LLM-Anwendungen (LLM01 Prompt Injection), die Arbeiten von
Greshake u. a. zu indirekter Prompt-Injection (2023), Microsofts „Spotlighting“ (Hines u. a., 2024) und
„Design Patterns for Securing LLM Agents against Prompt Injections“ (Beurer-Kellner u. a., 2025). Deren
Kernaussage: Schutz kommt aus der Begrenzung dessen, was ein Modell nach dem Lesen fremder Daten noch
auslösen kann. Inbound Lab geht den einfachsten Weg dorthin: ein reiner Extraktionsaufruf ohne Werkzeuge,
dessen Ergebnis nur fester Code und Menschen weiterverwenden.

## Hohes Risiko und Vier-Augen-Prinzip

Hochrisiko-Gründe (`security/risk.py`): Kategorie oder Text kündigt eine neue Bankverbindung an,
IBAN zum ersten Mal oder abweichend von der bekannten IBAN dieses Absenders (aus früheren Vorgängen),
IBAN von einem Absender ohne bestätigte Identität, Aufforderung zu Zahlung oder Löschung.

- Solche Vorgänge gehen immer in die Prüfung, nie automatisch ins Zielsystem.
- **Bankdaten**: Freigabe nur mit „Über zweiten Kanal verifiziert“ und einer Notiz, wie und mit wem
  (z. B. Rückruf unter der Nummer aus den Stammdaten, nie unter einer Nummer aus der Mail).
- **Vier-Augen-Prinzip** (Standard an, je Anwendungsfall abschaltbar): zwei verschiedene Personen geben
  frei. Die erste Freigabe wird mit Person und Zeit festgehalten (`review.first_approval`), API-Keys
  zählen nicht als Person. In Sandboxen gilt es auch (`LLM_PIPELINE_FOUR_EYES_SANDBOX_EXCEPTION=false`).
- Zahlungen löst Inbound Lab nie aus; das Zielsystem bekommt nur Daten.

## Pseudonymisierung

Vor externen Modellen (`LLM_PIPELINE_PSEUDONYMIZE_MODELS=external`, Standard) werden Personennamen,
E-Mail-Adressen, Telefonnummern, IBAN, BIC, Steuer- und USt-IDs, Adressen und Kennnummern durch feste
Platzhalter ersetzt (`[PERSON_1]`, `[IBAN_1]` …) und in der Antwort wieder eingesetzt. Die Zuordnung lebt
nur im Speicher, für eine Anfrage.

Rechtlich bleibt das **personenbezogen** (EDPB-Leitlinien 01/2025 zur Pseudonymisierung): Inbound Lab
kann die Platzhalter auflösen, und der Kontext der Mail bleibt erkennbar. Pseudonymisierung senkt das
Risiko, ersetzt aber weder Auftragsverarbeitung noch Rechtsgrundlage für die Übermittlung.

## Ort der Verarbeitung und Freigabe externer Modelle

- Standard ist das eingebaute Modell `mock` bzw. ein lokales Modell (`data_location: local`).
  `LLM_PIPELINE_LLM_DEFAULT_MODEL=mock`.
- **Externe Modelle (auch in der EU) erst nach Freigabe je Mandant und Modell** unter Einstellungen →
  „Ort der Verarbeitung“: Ein Admin bestätigt einen Text zum Datenort; gespeichert werden Person, Zeit,
  Modell, Ort und Text (`tenant.settings.model_opt_ins`, Protokoll `tenant.model_opt_in`). Zurücknehmen
  jederzeit (`tenant.model_opt_out`); danach verarbeitet der Worker keine Vorgänge mehr mit dem Modell.
  Bestehende Mandanten bekommen keine stillschweigende Freigabe.
- Angezeigt wird der Ort: „eigener Server“, „EU/EWR“, „USA, Standardvertragsklauseln“ (Anthropic,
  `transfer_basis` in den Overrides für andere) und für DeepSeek: „Nur für Test- und Beispieldaten. Keine
  echten personenbezogenen Daten: Übermittlung nach China ohne Angemessenheitsbeschluss, kein wirksamer
  Schutz möglich.“ Ein Modell in China kann nie Standardmodell eines Anwendungsfalls oder Postfachs sein.
- **Berufsgeheimnisträger** (§ 203 StGB, Einstellung je Mandant): nur lokale Modelle, Freigaben ruhen.
- Geprüft wird an jeder Stelle, an der ein Modell gewählt wird oder läuft: Einliefern (`403
  model_not_allowed`), Worker, Probelauf, Neu einordnen, Antwort- und Nachfrageentwürfe (Rückfall auf die
  Vorlage), Speichern von Anwendungsfällen und Postfächern (`services/model_access.py`).
- Fehlerantworten der Anbieter werden nie gespeichert (nur Status und Fehlerart);
  `LLM_PIPELINE_LLM_RECORD_DIR` und `LLM_PIPELINE_LLM_FALLBACK_TO_MOCK` sind im Betrieb verboten.
- Kundenmails dienen nie dem Training und nie der Auswertung: Die Auswertung (`evaluation/`) liest nur
  eigene Beispieldatensätze; ein Test stellt sicher, dass Pipeline, Modellanbindung und Auswertung keinen
  Datenbankzugriff haben (`tests/test_data_rights.py`).

## KI-Kennzeichnung ausgehender Mails

- Entwürfe vom Modell tragen in der Oberfläche „KI-Entwurf“, bis ein Mensch den Text ändert oder sendet.
- Beim Versand (Postfach-SMTP und globaler Zugang) steht im Kopf
  `X-RAUM5-AI-Assisted: draft-generated; model=<id>; human-approved=true` und `Auto-Submitted: no`
  (je Mandant abschaltbar, Standard an). Optional eine sichtbare Zeile „Mit KI-Unterstützung erstellt“
  (Standard aus). Das Protokoll hält `ai_generated` und das Modell fest.
- Gesendet wird nur nach Bestätigung (`confirm: true`) und nur an den Absender des Vorgangs. Der globale
  SMTP-Zugang ist kein Umweg: Vorgänge aus einem Postfach senden nur, wenn das Postfach es darf
  (`send_not_allowed`), alle anderen nur in Mandanten mit freigeschalteten Mail-Konten.

Einordnung nach KI-Verordnung: [ki-verordnung.md](ki-verordnung.md).

## Löschen, Betroffenenrechte, Protokoll

- Einzelnen Vorgang löschen (Admin): Mail-Text, Ergebnis, Prüfungen, Korrekturen, Zustellungen sofort;
  Protokoll `job.deleted`.
- Alle Daten eines Absenders oder einer Domain löschen (Einstellungen): `POST /jobs/delete-by-sender`
  mit Bestätigung, Protokoll `jobs.deleted_by_sender` mit Anzahl und SHA-256 der Angabe, nie der Adresse.
- Postfach entfernen, optional mit seinen Vorgängen.
- Liest das Betreiber-Team (Superadmin ohne Mitgliedschaft) Vorgänge eines Mandanten, steht das im
  Protokoll des Mandanten (`staff.read`).
- Aufbewahrung: Vorgänge `LLM_PIPELINE_RETENTION_JOB_DAYS` (30), Protokoll 180 Tage.

## Betrieb: Robustheit

- **Idempotenz**: `Idempotency-Key` (Kopf) oder Message-ID machen einen Eingang eindeutig je Mandant.
  Ein zweites Einliefern liefert `200` mit dem bestehenden Vorgang und `duplicate: true` statt eines
  neuen Vorgangs (Datenbank-Constraint, auch bei gleichzeitigen Anfragen). Derselbe Schlüssel mit anderem
  Inhalt (SHA-256 über den kanonischen Body) ergibt `409 idempotency_conflict`.
- **Hängende Vorgänge**: Steht ein Vorgang länger als `LLM_PIPELINE_WORKER_STUCK_MINUTES` (15) in
  „in Arbeit“, setzt der Worker ihn zurück; ebenso Zustellungen.
- **Unlesbare Mails** (kaputte Kodierung, zu groß) werden übersprungen, mit Protokoll `mail.unreadable`
  und Hinweis am Postfach.
- **Missbrauch von Postfächern** in offenen Sandboxen: nur mit bestätigter E-Mail-Adresse
  (`LLM_PIPELINE_MAIL_REQUIRE_VERIFIED_EMAIL`, Standard an), Freischaltung je Mandant
  (`LLM_PIPELINE_MAIL_TENANT_IDS`), Grenzen für Tests, Abrufe und Fehlversuche, keine privaten Ziele.
- **Anmeldung mit Google** ist für Inbound Lab gesperrt (`LLM_PIPELINE_OIDC_KUNDEN_BLOCKED_IDPS`); die
  Anmeldeseite erklärt es.

## Tests gegen Angriffe

`tests/adversarial/` enthält Mails mit verstecktem Text, Unicode-Tricks, verschleierten Links,
gefälschten Kopfzeilen, ähnlichen Domains, Anweisungen in Anhängen und Signaturen sowie Bankdaten-Betrug.
Jede Mail hat ein erwartetes Ergebnis (Quarantäne, Prüfung, Spam). Im Browser prüft
`frontend/e2e/security.spec.ts` die Abläufe mit den Demo-Daten aus `scripts/seed_security_demo.py`.

## Grenzen

- Erkennung von Anweisungsversuchen und Spam ist heuristisch; Angreifer passen sich an.
- Absender-Vertrauen hängt an DNS und am eigenen Mailserver; Konten, die übernommen wurden, bestehen alle
  Prüfungen. Deshalb gilt der zweite Kanal für Bankdaten immer.
- Pseudonymisierung erkennt nicht jede Angabe (freie Beschreibungen, seltene Namen).
