# Inbound Lab

Aus eingehenden E-Mails werden strukturierte Vorgänge. Die Pipeline erkennt die Art der Mail, liest die
Felder aus, die ein Kunde braucht, belegt jede Angabe mit der Stelle in der Mail, bewertet die
Sicherheit und schickt das Ergebnis an das System des Kunden. Was unsicher ist, landet in einer
Prüf-Warteschlange, statt still falsch durchzugehen.

Mandantenfähig: Jeder Kunde hat eigene Use-Cases, Zielsysteme, Postfächer und Benutzer.

```
Postfach (IMAP/POP3) ─┐                         ┌─ sicher ──► Zielsystem (REST / Webhook / Demo)
                      ├─► Job ─► Klassifizieren ─► Auslesen ─► Bewerten ─┤
POST /ingest ─────────┘                         └─ unsicher ─► Prüfung ─► Freigabe ─► Zielsystem
```

## Schnellstart

### Lokal ohne Docker

```bash
scripts/setup.sh
```

```bash
scripts/dev.sh
```

Danach:

| Oberfläche | Adresse |
|---|---|
| Admin | http://localhost:5173 |
| Demo-Zielsystem | http://localhost:5173/ziel/ |
| API-Doku | http://localhost:8000/docs |

Die Zugangsdaten der Demo stehen in `data/demo_credentials.txt`. Ohne `LLM_PIPELINE_OPENAI_API_KEY` in
der `.env` läuft alles mit dem Mock-Modell. Es spielt für die Beispielmails aufgezeichnete Antworten ab.
Das ist schnell, braucht kein Netz und liefert immer dasselbe Ergebnis.

### Mit Docker (Postgres)

```bash
cp .env.example .env    # Schlüssel eintragen, Befehle zum Erzeugen stehen in der Datei
docker compose up -d --build
docker compose exec backend cat /app/data/demo_credentials.txt
```

Mehr dazu in [docker/README.md](docker/README.md).

## Die Demo

Der Seed legt den Mandanten **Demo GmbH** mit drei Use-Cases an. Zu jedem gibt es fünf Beispielmails
im Playground:

| Use-Case | Kategorien | Ziel |
|---|---|---|
| Versicherung · Schadenmeldung | Sachschaden, Personenschaden, Haftpflicht, Sonstiges | Sammlung `schaeden` |
| Kundenservice | Sendungsstatus, Reklamation, Rückfrage, Kündigung, Sonstiges | Sammlung `tickets` |
| Bestellung ins ERP | Bestellung (mit Positionen), Bestelländerung, Angebotsanfrage | `auftraege`, Anfragen in `crm_leads` |

Ein guter Ablauf für eine Vorführung:
1. Im Admin auf **Vorführen** klicken und eine Beispielmail wählen. Die Belegstellen leuchten nacheinander auf, die Felder füllen sich, am Ende steht der Datensatz fürs Zielsystem.
2. **Ins System schicken** liefert die Mail wirklich ein. Ist sie sicher erkannt, führt ein Link direkt ins Demo-Zielsystem.
3. Dasselbe mit „Sturz auf Glatteis (Police fehlt)“. Sie landet im **Posteingang** unter „Zu prüfen“. Dort die Nummer ergänzen und freigeben.
4. In **Use-Cases** ein Feld oder eine Regel ändern und über „Testen“ sofort ausprobieren, ohne zu speichern.

## Einen Kunden einrichten

1. **Mandant anlegen** (Superadmin, Seite „Mandanten“), optional gleich mit erstem Admin. Mit Keycloak bekommt der erste Admin einen Einladungslink.
2. **Zielsystem anlegen** („Zielsysteme“):
   - **Aus Vorlage**: Zammad, Microsoft Teams (Benachrichtigung), n8n, Make, Lexware Office und sevDesk
     (nur Belegentwürfe) sowie Jira Cloud. Die Vorlage füllt Adresse, Anmeldung und Verbindungstest vor,
     siehe [docs/zielsysteme.md](docs/zielsysteme.md).
   - **REST-API**: Methode, URL, Header und Anmeldung (Bearer, Basic, API-Key-Header oder OAuth2 Client Credentials). Dazu die Erfolgscodes und optional der Pfad zur Vorgangsnummer in der Antwort.
   - **Webhook**: Die Pipeline schickt einen signierten POST an eine URL des Kunden, siehe [docs/webhook.md](docs/webhook.md).
   - **Demo-System**: das eingebaute Zielsystem für Vorführungen.
   - Zugangsdaten werden verschlüsselt gespeichert und nie wieder angezeigt. „Testen“ schickt ein Probe-Payload,
     „Verbindung testen“ (Vorlagen) prüft nur die Anmeldung, wo das Zielsystem das erlaubt.
3. **Use-Case anlegen** („Use-Cases“): leer oder als Kopie einer Vorlage.
   - Kategorien mit Beschreibung und typischen Wörtern.
   - Felder mit Typ, Pflicht und Beschreibung für das Modell. Bei Listen (z. B. Bestellpositionen) gibt es Spalten je Position.
   - Prioritätsregeln, z. B. `claim_amount ≥ 50000 → Dringend`.
   - Zielsysteme je Kategorie.
   - Prüfschwelle und „immer prüfen“.
   - **Daten fürs Zielsystem** (Mapping): eine JSON-Vorlage mit Platzhaltern. Sie legt fest, wie das Payload fürs Zielsystem aussieht. Die Live-Vorschau zeigt das Ergebnis.
   - Jedes Speichern erzeugt eine neue Version. Jeder Vorgang merkt sich seine Version. Aufbewahrt werden
     die letzten 50 Versionen (`LLM_PIPELINE_MAX_USE_CASE_VERSIONS`) und alle, auf die noch Vorgänge verweisen.
   - Grenzen je Konfiguration: höchstens 200 kB, 20 Kategorien, 25 Felder je Kategorie (inkl. gemeinsamer),
     15 Unterfelder, 50 Auswahlwerte, 30 Stichwörter und 30 Prioritätsregeln mit je 10 Bedingungen;
     Beschreibungen bis 2000, Prompt-Hinweise und Nachfrage-Hinweise bis 4000 Zeichen. Gespeicherte ältere
     Versionen bleiben lesbar, auch wenn sie darüber liegen.
4. **Mail-Eingang**: ein **Postfach** (IMAP oder POP3) pro Use-Case, siehe [Mail-Konten](#mail-konten), oder ein
   **API-Key** für `POST /ingest`.
5. **Mitglieder** einladen. *Admins* richten ein, *Prüfer* arbeiten die Warteschlange ab.
6. **Nachfragen**: Fehlen Pflichtfelder, entwirft die App eine Rückfrage. Sie geht nur an den Absender des
   Vorgangs (ein anderer Empfänger wird abgelehnt), höchstens `LLM_PIPELINE_RATE_LIMIT_FOLLOWUPS_PER_MINUTE`
   je Mandant und Minute; das Protokoll hält nur Prüfsumme und Länge des Texts fest. Stammt der Vorgang
   aus einem Postfach im Modus „Senden nach Freigabe“, geht die Nachfrage über dessen SMTP-Zugang;
   sonst über den globalen SMTP-Zugang (`LLM_PIPELINE_SMTP_*`). Ohne beides gibt es keinen Versand.

Sonderwünsche, die das Formular nicht abdeckt, gehen über die JSON-Ansicht des Use-Case-Editors. Für
eine neue Art von Zielsystem kommt eine Vorlage in `backend/app/connectors/templates.py` oder ein Typ in
`backend/app/connectors/` dazu. Die Pipeline bleibt dabei unverändert.

### Mapping

```json
{
  "title": "{{ summary }}",
  "priority": "{{ priority }}",
  "customer": { "number": "{{ fields.customer_number }}", "email": "{{ email.sender_email }}" },
  "lines": "{{ fields.positions }}",
  "queue": "{{ {'complaint': 'Reklamation'}.get(category, 'Support') }}"
}
```

- Ein Platzhalter allein behält den Typ. Zahlen bleiben Zahlen, Listen bleiben Listen.
- Verfügbar sind:
  - `summary`, `category`, `category_label`, `priority`, `confidence`
  - `fields.*` und `missing_fields`
  - `email.subject`, `email.sender_email`, `email.sender_name`, `email.message_id`
  - `job.id`, `use_case.slug`
- Erlaubt sind nur Ausdrücke in `{{ … }}`: keine `{% … %}`-Anweisungen (Schleifen, `set`, `if`-Blöcke)
  und keine `{# … #}`-Kommentare. Bedingungen gehen als Ausdruck: `{{ 'ja' if fields.injury else 'nein' }}`.
- Filter: `default`, `upper`, `lower`, `title`, `capitalize`, `trim`, `truncate`, `replace`, `join`,
  `length`, `first`, `last`, `list`, `sort`, `unique`, `map`, `select`, `reject`, `selectattr`,
  `rejectattr`, `dictsort`, `items`, `int`, `float`, `round`, `abs`, `sum`, `min`, `max`, `string`,
  `tojson`, `urlencode`, `escape`, `wordcount`, `attr`, `count`, `reverse`. Methoden nur zum Lesen,
  z. B. `.get()` auf Objekten, `.split()`, `.strip()`, `.lower()` auf Text. Keine globalen Funktionen.
- Grenzen: ganze Zahlen bis 2**64, Exponenten bis 64, Texte und Listen aus `*`, `+`, `join` und
  `replace` bis 64 kB, `%` nur für Zahlen, 8000 Zeichen je Vorlagen-String, Ergebnis bis 256 kB.
- Gerendert wird in einer Jinja-Sandbox in einem eigenen Prozess ohne Zugangsdaten, mit Speichergrenze
  und hartem Zeitlimit (`LLM_PIPELINE_MAPPING_*`, siehe [docker/README.md](docker/README.md)). Läuft eine
  Vorlage aus dem Ruder, scheitert nur dieses Mapping: Der Vorgang landet mit `mapping_error` in der Prüfung.
- Versionen, die vor diesen Regeln gespeichert wurden, bleiben lesbar; ein Mapping mit `{% … %}` schlägt
  dann beim Rendern fehl und muss angepasst werden.

### Mail per API einliefern

```bash
curl -X POST http://localhost:5173/api/ingest \
  -H "X-API-Key: ilab_..." -H "Content-Type: application/json" \
  -d '{"use_case": "kundenservice", "subject": "Wo bleibt mein Paket?", "sender_email": "kunde@example.org", "text": "..."}'
```

Die Antwort ist `202` mit `job_id`. Den Status gibt es unter `GET /api/jobs/{job_id}`. Doppelt wird
nichts: Mit dem Kopf `Idempotency-Key` (oder derselben `message_id`) antwortet ein zweites Einliefern mit
`200`, dem bestehenden Vorgang und `"duplicate": true`. Kommt derselbe `Idempotency-Key` mit anderem
Inhalt (Hash über den kanonischen JSON-Body), antwortet die API mit `409` und `idempotency_conflict`. Modelle, die der Mandant nicht freigegeben hat,
lehnt die API mit `403` und `model_not_allowed` ab.

## Mail-Konten

Ein Postfach verbindet ein echtes Mail-Konto mit einem Use-Case. Der Dienst `mail_ingest` ruft es im
eingestellten Abstand ab; jede neue Mail wird ein Vorgang. Einrichten unter „Postfächer“ (nur Admins).

**Einrichten**

1. „Neues Postfach“, Vorlage wählen (z. B. Posteo) oder Server selbst eintragen.
2. Protokoll: **IMAP** (empfohlen, liest einen Ordner) oder **POP3** (nur Posteingang).
3. Verschlüsselung: SSL/TLS oder STARTTLS. Unverschlüsselt geht nicht; Zertifikate werden immer geprüft,
   mindestens TLS 1.2, wahlweise „nur TLS 1.3“. Die ausgehandelte Version und der Cipher stehen in der Liste.
4. Benutzername und Passwort. Das Passwort wird verschlüsselt gespeichert (`LLM_PIPELINE_ENCRYPTION_KEY`),
   nie wieder angezeigt und nie protokolliert. Leer lassen beim Bearbeiten behält es.
5. Zugriff wählen (siehe unten), Use-Case und optional ein Modell.
6. „Verbindung testen“: meldet sich an, zählt die Nachrichten und listet die Ordner, nur lesend.
   Im Modus „Senden nach Freigabe“ meldet es sich zusätzlich beim SMTP-Server an, ohne etwas zu senden.
7. Optional die Kennung des eigenen Mailservers (`authserv-id` in `Authentication-Results`), damit dessen
   SPF-, DKIM- und DMARC-Ergebnisse zählen (siehe [docs/sicherheit.md](docs/sicherheit.md)).

Neue Postfächer brauchen eine bestätigte E-Mail-Adresse (`LLM_PIPELINE_MAIL_REQUIRE_VERIFIED_EMAIL`,
Standard an) und einen freigeschalteten Mandanten (`LLM_PIPELINE_MAIL_TENANT_IDS`). Nach drei falschen
Passwörtern pausiert ein Postfach, bis jemand das Passwort neu eingibt.

**Zugriff**

| Modus | Was Inbound Lab im Postfach tut |
|---|---|
| Nur lesen (Standard) | Liest neue Mails. Keine Gelesen-Markierung, kein Verschieben, kein Löschen. Antworten lassen sich entwerfen und kopieren. |
| Entwürfe ablegen | Zusätzlich auf Klick ein Antwortentwurf im Entwurfsordner (IMAP `APPEND`, Ordner mit Kennzeichen `\Drafts`, sonst der eingetragene Name, sonst Drafts/Entwürfe). Nur IMAP. |
| Senden nach Freigabe | Zusätzlich Versand über SMTP, aber nur nach ausdrücklicher Bestätigung in der Oberfläche, nur an den Absender des Vorgangs. Kopie in den Gesendet-Ordner (nur IMAP). |

Welche Modi wählbar sind, legt der Betrieb fest: `LLM_PIPELINE_MAIL_ACCESS_MODES`, Standard `["read_only"]`.
Für Entwürfe und Versand `["read_only","drafts","send_with_approval"]` setzen. Wird ein Modus später wieder
gesperrt, behalten Postfächer ihn, können aber weder ablegen noch senden.

Automatisch gesendet wird nie. Antworten tragen `In-Reply-To` und `References`, damit sie im Mailprogramm
im richtigen Verlauf landen. Das Protokoll hält bei Entwurf und Versand nur Prüfsumme und Länge des Texts
fest, nie den Text oder die Adresse. Grenzen: `LLM_PIPELINE_RATE_LIMIT_REPLIES_PER_MINUTE` (abgelegt oder
gesendet, je Mandant, Standard 5), `LLM_PIPELINE_RATE_LIMIT_REPLY_DRAFTS_PER_MINUTE` (Entwürfe des Modells,
je Benutzer, 20), `LLM_PIPELINE_RATE_LIMIT_MAILBOX_TESTS_PER_MINUTE` (Verbindungstests je Benutzer, 10).

Wie „nur lesen“ technisch gesichert ist (Befehlssperre, `EXAMINE`, `BODY.PEEK[]`, kein `DELE`) und wie
weitere Kanäle wie Matrix dazukämen: [docs/kanaele.md](docs/kanaele.md).

**Import**

- Erster Abruf: nur Mails der letzten 7 Tage (einstellbar 0 bis 90). Danach nur, was neu dazukommt
  (IMAP: UID und UIDVALIDITY, POP3: UIDL).
- Höchstens 50 Mails je Abruf, Mails über 10 MB werden übersprungen (beides einstellbar).
- Anhänge: gespeichert werden nur Name, Typ und Größe. Der Inhalt wird weder gespeichert noch an das
  Sprachmodell gegeben.
- POP3: Manche Anbieter markieren Mails nach `RETR` als abgeholt oder verschieben sie, je nach Einstellung
  im Konto. Inbound Lab löscht nie (`DELE` ist gesperrt); im Zweifel IMAP nehmen.

**Beispiel Posteo** (Werte aus Anleitungen Dritter; vor dem Einsatz mit der Hilfe von Posteo abgleichen)

| | Server | Port | Verschlüsselung |
|---|---|---|---|
| IMAP | `posteo.de` | 993 | SSL/TLS |
| POP3 | `posteo.de` | 995 | SSL/TLS |
| SMTP | `posteo.de` | 465 oder 587 | SSL/TLS bzw. STARTTLS |

Benutzername ist die vollständige Adresse. Vorschlag für den Einstieg: Stufe 1 „Nur lesen“ mit dem
lokalen Modell, Stufe 2 „Entwürfe ablegen“, Stufe 3 „Senden nach Freigabe“.

**Datenschutz**

- Mails enthalten personenbezogene Daten Dritter. Mit einem externen Modell gehen Text und Betreff
  (pseudonymisiert) an dessen Anbieter. Externe Modelle, auch in der EU, nutzt ein Mandant erst, nachdem
  ein Admin sie unter Einstellungen → „Ort der Verarbeitung“ freigegeben hat (mit Protokoll).
- Für echte Mails ein lokales Modell (z. B. llama.cpp, siehe [Sprachmodelle](#sprachmodelle)) oder ein
  Anbieter in der EU mit Auftragsverarbeitungsvertrag. DeepSeek nur mit Testdaten, nie als Standardmodell.
  Berufsgeheimnisträger stellen den Mandanten auf „nur lokale Modelle“.
- Vorgänge werden nach `LLM_PIPELINE_RETENTION_JOB_DAYS` gelöscht; im Postfach selbst bleibt alles, wie es war.
  Admins löschen einzelne Vorgänge, alle Vorgänge eines Absenders oder einer Domain (Einstellungen) oder
  beim Entfernen eines Postfachs dessen Vorgänge.
- Die Rechtstexte unter `frontend/public/` beschreiben den Betrieb auf raum5.tech. Wer dort Postfächer
  freischaltet, passt sie an (siehe Hinweise in `datenschutz.html`).

## Anmeldung, Mandanten und Sandboxen

Es gibt zwei Betriebsarten (`LLM_PIPELINE_AUTH_MODE`):

- **`password`** – nur für Entwicklung und Tests. Der Seed legt Demo-Benutzer mit Passwort an.
- **`oidc`** – öffentlicher Betrieb auf raum5.tech. Anmeldung nur über RAUM5-Keycloak, Passwort-Endpunkte
  gibt es dann nicht (404), der Seed legt keine Benutzer an.

Im Modus `oidc`:

- **Kunden** melden sich im Realm `kunden` an (E-Mail und Passwort, Passkey oder Google, Client `inbound`).
  Ein Konto ist über Issuer und `sub` festgelegt; die E-Mail-Adresse dient nur der Anzeige und den Einladungen.
- Nach der ersten Anmeldung stimmt man in der App den **Nutzungsbedingungen** zu
  (`LLM_PIPELINE_TERMS_VERSION`). Bis dahin beantwortet die API alles außer Konfiguration, eigenem Konto,
  Zustimmung, Abmelden und Konto löschen mit `403` und dem Code `terms_required`.
- Mit der Zustimmung entsteht die eigene **Sandbox**: ein Mandant mit drei Demo-Use-Cases auf dem Modell
  `mock`, man selbst ist Admin. Admins laden weitere Personen per Link ein (7 Tage gültig, einmalig, nur
  für die eingeladene E-Mail-Adresse). Mitglieder haben je Mandant eine Rolle; wer mehreren Mandanten
  angehört, wechselt oben links. Die Inhaberin oder der Inhaber einer Sandbox kann nur selbst die
  Admin-Rolle abgeben oder gehen; der letzte Admin bleibt immer (geprüft unter Sperre des Mandanten).
- **RAUM5-Team** meldet sich im Realm `raum5` an (Client `inbound-staff`, MFA). Superadmin wird nur, wessen
  Keycloak-`sub` in `LLM_PIPELINE_SUPERADMIN_STAFF_SUBJECTS` steht (Rückfall bzw. Zusatzbedingung:
  `LLM_PIPELINE_SUPERADMIN_STAFF_USERNAMES`); geprüft wird bei jeder Anfrage, alle anderen Team-Konten werden
  abgewiesen.
- Einladungen nimmt nur an, wessen E-Mail-Adresse Keycloak bestätigt hat (`email_verified`).
  Einladungslinks haben die Form `…/einladung#<token>`: Das Token steht im Fragment, geht also an keinen
  Server und in keinen Referer. Die App legt es beim Öffnen im `sessionStorage` des Tabs ab, entfernt es
  aus der Adresszeile und behält es über die Anmeldung bei Keycloak hinweg (nie in `next`). Die Seite
  `/einladung` wird mit `Referrer-Policy: no-referrer` ausgeliefert. Alte Links mit dem Token im Pfad
  (`/einladung/<token>`) zeigen „Link ungültig, bitte neuen Link anfordern“.
- Abmelden, Rollenwechsel und Entfernen aus einem Mandanten beenden alle Sitzungen des Betroffenen
  (Sitzungsepoche im Cookie).
- Das Backend führt den Code-Flow mit PKCE selbst durch und prüft das ID-Token (RS256, Issuer, Audience,
  Nonce). Die Sitzung ist ein signiertes HttpOnly-Cookie (8 Stunden); schreibende Anfragen mit Cookie
  brauchen den Header `X-Requested-With: inbound-lab` und, falls vorhanden, den eigenen Origin.
  API-Keys (`X-API-Key`) funktionieren unverändert.
- Unter „Mein Konto“ löscht man Konto und Daten selbst. Grenzen je Mandant, Aufbewahrungsfristen und der
  SSRF-Schutz für Zielsysteme sind in [docker/README.md](docker/README.md) beschrieben, die
  Monitoring-Ereignisse in [MONITORING_EVENTS.md](MONITORING_EVENTS.md).
- Rechtstexte liegen statisch unter `/datenschutz` und `/agb` (`frontend/public/`).

Einrichtung der Keycloak-Clients und alle Variablen für raum5.tech: [docker/README.md](docker/README.md).

## Wie die Sicherheit entsteht

1. **Klassifizieren**: Das Modell wählt eine Kategorie und gibt dazu hoch, mittel oder niedrig an.
2. **Auslesen** nach dem Schema der Kategorie. Pro Feld kommen ein Wert, ein wörtliches Zitat als Beleg und eine Selbsteinschätzung. Das Schema wird aus den Felddefinitionen erzeugt und im strikten JSON-Modus erzwungen.
3. **Bewerten**:
   - Ein Beleg zählt nur, wenn das Zitat wirklich in der Mail steht. Der Vergleich ist tolerant gegenüber Leerzeichen und Tippfehlern.
   - Werte werden nach Typ geprüft und normalisiert, z. B. „4.800 €“ → 4800 und „14.12.2026“ → 2026-12-14.
   - Die Sicherheit des Vorgangs ist das Minimum aus Klassifikation und Pflichtfeldern.
4. **Prüfung**, wenn mindestens einer dieser Gründe zutrifft:
   - die Sicherheit liegt unter der Schwelle
   - ein Pflichtfeld fehlt, oder ein Wert ist ungültig
   - die Kategorie verlangt „immer prüfen“, oder es ist kein Zielsystem hinterlegt
   - das Mapping schlägt fehl
5. Korrekturen in der Prüfung werden gespeichert. Die Statistik des Use-Cases zeigt pro Feld, wie oft korrigiert wurde.

Davor und daneben laufen feste Schutzschichten: Bereinigung versteckter Inhalte, Absender-Prüfung (DKIM,
DMARC, SPF des eigenen Mailservers, S/MIME, ähnliche Domains, TLS), Spamfilter, Quarantäne bei
Anweisungsversuchen, Pseudonymisierung, Werte- und Belegprüfung, Hochrisiko-Regeln mit Vier-Augen-Prinzip
und zweitem Kanal für Bankdaten, Prüfung ausgehender Antworten. Das Modell hat keine Werkzeuge; Code
entscheidet, Menschen bestätigen. Alles dazu: [docs/sicherheit.md](docs/sicherheit.md), Einordnung nach
KI-Verordnung: [docs/ki-verordnung.md](docs/ki-verordnung.md).

## Sprachmodelle

| ID | Anbieter | Hinweis |
|---|---|---|
| `gpt-5.2`, `gpt-5-mini`, … | OpenAI | `LLM_PIPELINE_OPENAI_API_KEY` |
| `mistral-large`, `mistral-small` | Mistral (EU) | `MISTRAL_API_KEY` |
| `ionos-llama-3.3-70b` | IONOS AI Model Hub (DE) | `IONOS_AI_TOKEN`, Endpunkt vor Produktivbetrieb prüfen |
| `deepseek-flash` | DeepSeek (Server in China) | `DEEPSEEK_API_KEY`, experimentell, nur JSON-Modus ohne Schema, **nur Testdaten** |
| `llama3.1:8b` u. a. | Ollama, lokal | experimentell, das strikte Schema schaffen kleine Modelle oft nicht |
| `mock` | eingebaut | Aufnahmen und Heuristik, für Tests und Demo ohne Netz |

- Freigegeben werden die Modelle über `LLM_PIPELINE_LLM_MODEL_IDS`.
- Jeder Use-Case und jedes Postfach kann ein eigenes Modell wählen.
- Weitere OpenAI-kompatible Endpunkte gehen über `LLM_PIPELINE_LLM_MODEL_OVERRIDES` (siehe `backend/app/llm/model_config.py`).
- Jedes Modell hat einen Datenort (`local`, `eu`, `us`, `cn`); `/models` liefert ihn mit, dazu, ob der
  Mandant es freigegeben hat. Für eigene Einträge `"data_location"` und bei `us` die Grundlage der
  Übermittlung (`"transfer_basis"`, z. B. „Standardvertragsklauseln“) in den Overrides setzen.
- Standardmodell ist `mock` (`LLM_PIPELINE_LLM_DEFAULT_MODEL`). Lokale Modelle sind immer erlaubt, externe
  erst nach Freigabe je Mandant (siehe [docs/sicherheit.md](docs/sicherheit.md#ort-der-verarbeitung-und-freigabe-externer-modelle)).
- Lokaler llama.cpp-Server (OpenAI-kompatibel, ohne Schlüssel) für Postfächer, z. B.:

  ```bash
  LLM_PIPELINE_LLM_MODEL_IDS='["mock","qwen3-8b"]'
  LLM_PIPELINE_LLM_MODEL_OVERRIDES='{"qwen3-8b": {"provider": "openai_compatible", "display_name": "Qwen3 8B (lokal)",
    "base_url": "http://llama:8080/v1", "api_model_name": "qwen3-8b", "json_mode": "json_object",
    "data_location": "local", "experimental": true}}'
  ```

  Ohne `api_key_env` wird kein Schlüssel geschickt. Liegt der Server im eigenen Netz, braucht es
  `LLM_PIPELINE_ALLOW_PRIVATE_TARGETS=true` nicht: das gilt nur für Zielsysteme und Postfächer.
- `LLM_PIPELINE_LLM_RECORD_DIR` speichert echte Antworten als neue Aufnahmen für den Mock (nur Entwicklung;
  im Betrieb verweigert der Start, ebenso `LLM_PIPELINE_LLM_FALLBACK_TO_MOCK`).

## Entwicklung

```bash
python3.12 -m venv .venv
.venv/bin/pip install --no-deps --require-hashes -r backend/requirements.lock   # wie im Image
.venv/bin/pip install -r requirements-dev.txt
.venv/bin/pytest                      # SQLite + Mock, ohne Netz (Keycloak wird in den Tests nachgebildet)
.venv/bin/ruff check backend worker tests
cd frontend && npm run typecheck && npm test && npm run build
BASE_PATH=/inbound/app/ npm run build  # Build für den Betrieb unter einem Pfad
```

### Tests der Oberfläche

```bash
cd frontend
npm test                 # Komponententests (Vitest, jsdom), ohne Netz, wenige Sekunden
npm run test:watch       # dasselbe beim Entwickeln
```

- Tests liegen neben den Seiten (`src/**/*.test.tsx`). Sie rendern die ganze App mit Router und Anmeldung;
  die API ist auf Ebene von `fetch` nachgebildet (`src/test/api-mock.ts`). Eine Anfrage, für die ein Test
  keine Antwort vorsieht, lässt ihn scheitern.
- Die Antworten stammen aus der echten API: `tests/test_ui_contract.py` spielt einen Ablauf gegen das
  Backend durch (Demo-Seed, Mock-Modell) und vergleicht die Form jeder Antwort mit
  `frontend/src/test/contract.json`. Ändert sich eine Antwort, schlägt dieser Backend-Test fehl; fehlt ein
  Feld, das `src/api.ts` erwartet, schlägt `npm run typecheck` fehl. Neu schreiben mit
  `UPDATE_UI_CONTRACT=1 .venv/bin/pytest tests/test_ui_contract.py`.
- Barrieren prüft axe-core (WCAG 2.1 A/AA) in `expectNoA11yViolations()`; Farbkontraste kann jsdom nicht
  messen, die Farben in `index.css` sind auf 4.5:1 ausgelegt.

Rauchtests im Browser (Playwright) starten Backend (SQLite, Passwort-Anmeldung, Mock-Modell, frischer
Demo-Seed) und Vite selbst:

```bash
cd frontend
npx playwright install chromium        # einmalig
npm run e2e                            # Desktop und Tablet-Breite (820 px)
E2E_PYTHON=/pfad/zu/python npm run e2e # falls das Backend nicht in .venv liegt
SCREENSHOTS_DIR=/tmp/bilder npm run e2e -- screens   # Bildschirmfotos der Hauptseiten
SCREENSHOTS_DIR=/tmp/bilder npx playwright test screens-security --project=desktop   # Sicherheitsfunktionen
```

Das E2E-Backend lädt zusätzlich `scripts/seed_security_demo.py`: zwei Postfächer über einen lokalen
IMAP-Testserver (TLS 1.3 und 1.2), eine echte Rechnung mit DKIM, eine gefälschte Bankdaten-Änderung von
einer ähnlichen Domain, eine Mail mit verstecktem Anweisungsversuch, Spam und eine S/MIME-signierte Mail.
DNS, Vertrauensanker und Modellantworten sind dabei nachgebildet. `e2e/security.spec.ts` prüft damit
Quarantäne, „Kein Spam“, Vier-Augen-Freigabe, KI-Entwurf und TLS-Anzeige.

```bash
python -m evaluation.runner --use-case all --models gpt-5.2 --limit 20
```

Der letzte Befehl ist die Auswertung gegen die Gold-Daten. Sie braucht einen API-Key, siehe
[evaluation/README.md](evaluation/README.md).

Abhängigkeiten: `backend/requirements.txt` und `ticket_service/requirements.txt` nennen die direkten
Abhängigkeiten mit Bereichen, die Images installieren aus den Lock-Dateien (feste Versionen mit Hashes).
Nach einer Änderung neu erzeugen (Befehl jeweils im Kopf der Lock-Datei, z. B.
`uv pip compile backend/requirements.txt --python-version 3.12 --python-platform x86_64-manylinux_2_28
--generate-hashes -o backend/requirements.lock`), ebenso `requirements-dev.txt` aus `requirements-dev.in`.

Neue Datenbankmigration nach einer Modelländerung:

```bash
cd backend && python -m alembic -c alembic.ini revision --autogenerate -m "beschreibung"
```

| Ordner | Inhalt |
|---|---|
| `backend/app/usecases/` | Use-Case-Profil, Schema-Erzeugung, Regeln, Mapping |
| `backend/app/pipeline/` | Klassifizieren, Auslesen, Belegprüfung, Bewertung, Verlauf abschneiden |
| `backend/app/security/` | Schutzschichten ([docs/sicherheit.md](docs/sicherheit.md)) |
| `backend/app/privacy/` | Erkennen und Pseudonymisieren personenbezogener Angaben |
| `backend/app/connectors/` | REST, Webhook, Demo; Vorlagen für verbreitete Zielsysteme in `templates.py` |
| `backend/app/services/` | Jobs, Zustellung, Mail-Ingest, Antworten |
| `backend/app/channels/` | IMAP, POP3, SMTP mit Befehlssperre ([docs/kanaele.md](docs/kanaele.md)) |
| `backend/app/routes/` | API (OpenAPI unter `/docs`, Export in `docs/openapi.json`) |
| `backend/app/demo/` | Demo-Use-Cases, Beispielmails, Seed |
| `worker/` | Job- und Zustell-Worker, Abruf der Postfächer |
| `frontend/` | Admin-Frontend |
| `ticket_service/`, `ticket_frontend/` | Demo-Zielsystem (Oberfläche unter `/ziel/`, Daten über `/api/demo-target`) |
| `evaluation/` | Gold-Daten und Auswertung |
| `website/` | Produktseite raum5.tech/inbound |
