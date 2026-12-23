# Betrieb mit Docker

## Dienste

| Dienst | Aufgabe | Erreichbar |
|---|---|---|
| `frontend` | nginx ohne root: Admin unter `/`, Demo-Zielsystem unter `/ziel/`, Rechtstexte, leitet `/api/` an das Backend weiter | Port 5173 |
| `backend` | FastAPI; führt beim Start die Migrationen aus und legt optional die Demo an | intern |
| `worker` | verarbeitet Jobs und Zustellungen, skalierbar | intern + Internet |
| `mail_ingest` | ruft die Postfächer der Mandanten ab (IMAP oder POP3), nur lesend | intern + Internet |
| `ticket_service` | Demo-Zielsystem (Datenhaltung), nur über das Backend erreichbar, verlangt `DEMO_TARGET_TOKEN` | intern |
| `postgres` | Datenbank | intern |
| `ollama` | lokale Modelle, nur mit `--profile with-ollama` | intern |

Das Netz `internal` hat keinen Zugang nach außen. Internet bekommen nur `backend`, `worker` und
`mail_ingest`, über das Netz `egress`: Sie rufen LLM-APIs, Mail-Server und Kundensysteme auf. Das Backend
braucht Mail-Server für „Verbindung testen“, für Entwürfe im Postfach (IMAP) und für den Versand nach
Freigabe (SMTP).

## Start

```bash
cp .env.example .env
```

In der `.env` diese vier Werte setzen:
- `POSTGRES_PASSWORD`
- `LLM_PIPELINE_SECRET_KEY` (mindestens 32 Zeichen)
- `LLM_PIPELINE_ENCRYPTION_KEY`
- `DEMO_TARGET_TOKEN`

Die Befehle zum Erzeugen stehen in der Datei.

```bash
docker compose up -d --build
docker compose ps
docker compose exec backend cat /app/data/demo_credentials.txt
```

- **Ohne API-Key:** In der `.env` `DEMO_SEED_MODEL=mock` setzen. Dann nutzen die Demo-Use-Cases das Mock-Modell mit aufgezeichneten Antworten.
- **Feste Passwörter für die Vorführung:** `DEMO_ADMIN_PASSWORD` und `DEMO_SUPERADMIN_PASSWORD` setzen.
- **Ohne automatischen Seed:** `DEMO_SEED=false`. Den ersten Superadmin legst du dann einmal mit `docker compose exec backend python scripts/seed_demo.py` an. Das legt auch den Demo-Mandanten an, den du danach unter „Mandanten“ deaktivieren kannst.

Lokal gilt die Anmeldung mit Passwort (`LLM_PIPELINE_AUTH_MODE=password`). Das ist nur für Entwicklung
und Tests gedacht.

## Hinter einem Reverse Proxy

Der Container `frontend` ist ein einfacher HTTP-Server auf Port 5173. Ein vorgeschaltetes nginx, Caddy
oder Traefik übernimmt TLS. Die API liegt unter `<App>/api`, auch für `POST /api/ingest` mit API-Key.
CORS-Freigaben sind nicht nötig, weil Oberfläche und API denselben Ursprung haben.

- **Unter einem Pfad** (z. B. `/inbound/app/`): Das Image mit `BASE_PATH=/inbound/app/` bauen. Der
  Reverse Proxy entfernt das Präfix und leitet an `/` des Containers weiter.
- **Client-IP:** `TRUSTED_PROXY` ist die Adresse oder das Netz (CIDR), aus dem der Reverse Proxy den
  Container erreicht. Nur von dort übernimmt nginx `X-Forwarded-For` und `X-Forwarded-Proto` und reicht
  genau eine geprüfte Adresse an das Backend weiter.
- **Sicherheits-Header** setzt der Container selbst (CSP, `frame-ancestors 'none'`,
  `X-Content-Type-Options`, `Referrer-Policy`, auf `/einladung` `no-referrer`). HSTS gehört zum TLS-Proxy;
  eine eigene CSP sollte der Proxy nicht zusätzlich setzen (Browser wenden dann beide an).
- **Content-Security-Policy:** Beim Start berechnet `csp.envsh` (im Image unter
  `/docker-entrypoint.d/18-inbound-csp.envsh`) sie aus `PUBLIC_BASE_URL` (Compose übergibt
  `LLM_PIPELINE_PUBLIC_BASE_URL`) und dem `BASE_PATH` aus dem Build. Skripte, Styles und Schriften kommen
  dann nur aus `<App>/assets/`, `<App>/ziel/assets/` (Styles auch `<App>/legal.css`), API-Aufrufe nur an
  `<App>/api/`. Erlaubt ist außerdem die Reichweitenmessung, die der nginx von raum5.tech vor `</head>`
  einfügt: `<Origin>/u/script.js` (script-src) und `<Origin>/u/api/send` (connect-src). Ohne gültige
  `PUBLIC_BASE_URL` gilt `'self'`. Die Oberfläche funktioniert nur unter genau dieser Adresse, lokal also
  unter `http://localhost:5173` (nicht `127.0.0.1`), wie es auch die Origin-Prüfung des Backends verlangt.
- **Zwischenspeichern:** HTML (`index.html`, Rechtstexte) mit `Cache-Control: no-store`, die Dateien unter
  `assets/` (Hash im Namen) ein Jahr `immutable`.
- **Weitergeleitete Header:** An das Backend gehen nur die geprüfte Client-IP und das Protokoll;
  `X-Forwarded-Host`, `X-Forwarded-Port`, `X-Forwarded-Prefix`, `Forwarded` und `X-Real-IP` werden geleert.
- **Image:** `nginx/nginx-unprivileged:stable-alpine` (uid 101; das alte `nginxinc/…` wird nicht mehr gepflegt, Port 5173). Für Sicherheitsupdates
  regelmäßig mit `docker compose build --pull frontend` neu bauen.

Der Port lässt sich mit `ADMIN_PORT` in der `.env` ändern.

## Betrieb auf raum5.tech (Keycloak)

Öffentlich unter `https://raum5.tech/inbound/app/`, Anmeldung nur über RAUM5-Keycloak.

### Wege

| Öffentlich | Container | Ziel |
|---|---|---|
| `https://raum5.tech/inbound/app/*` | `frontend:5173/*` (Präfix entfernt) | Admin, `/ziel/`, `/datenschutz`, `/agb` |
| `https://raum5.tech/inbound/app/api/*` | `frontend:5173/api/*` → `backend:8000/*` | API |
| `https://raum5.tech/inbound/app/api/health` | → `backend:8000/health` | Lebenszeichen für das Monitoring |
| – | `frontend:5173/health` | Lebenszeichen des Containers (Docker-Healthcheck) |

`backend`, `worker`, `ticket_service` und `postgres` sind nie öffentlich. `mail_ingest` wird auf raum5.tech
bisher nicht gestartet (kein Postfach-Abruf), der globale SMTP-Zugang bleibt leer. Postfächer freischalten:
siehe „Mail-Konten“ unten.

### Keycloak

| Realm | Client | Zweck | Redirect-URI | Post-Logout-Redirect |
|---|---|---|---|---|
| `kunden` | `inbound` (vertraulich) | Kunden, Selbstregistrierung, Google, Passkeys | `https://raum5.tech/inbound/app/api/auth/oidc/kunden/callback` | `https://raum5.tech/inbound/app/` |
| `raum5` | `inbound-staff` (vertraulich) | RAUM5-Team mit MFA | `https://raum5.tech/inbound/app/api/auth/oidc/staff/callback` | `https://raum5.tech/inbound/app/` |

Beide Clients: Standard Flow mit PKCE (S256), Client-Authentifizierung mit Secret, Scopes
`openid email profile`. Das Backend ruft Discovery, JWKS und den Token-Endpunkt selbst auf; dafür
muss der Name `raum5.tech` im Container auf den nginx des Servers zeigen (`extra_hosts`).

Superadmin wird nur, wer sich im Realm `raum5` anmeldet **und** auf der Allowlist steht:

- `LLM_PIPELINE_SUPERADMIN_STAFF_SUBJECTS` (empfohlen): JSON-Liste der Keycloak-`sub` (Benutzer-ID im Realm
  `raum5`, in der Keycloak-Konsole unter „Users“ → „ID“). Ist sie gesetzt, muss der `sub` passen.
- `LLM_PIPELINE_SUPERADMIN_STAFF_USERNAMES`: JSON-Liste der `preferred_username`. Ohne `sub`-Liste ist sie der
  Rückfall; sind beide gesetzt, müssen beide passen.

Die Allowlist gilt bei jeder Anfrage, nicht nur bei der Anmeldung: Wer entfernt wird, verliert den Zugang
sofort. Andere Team-Konten werden abgewiesen und nicht angelegt.

Jedes Sitzungs-Cookie trägt die Sitzungsepoche des Benutzers (`users.session_epoch`). Abmelden, ein
Rollenwechsel, das Entfernen aus einem Mandanten, das Deaktivieren eines Mandanten (für alle Mitglieder) und
der Verlust der Superadmin-Rechte erhöhen sie; ältere
Cookies (auch kopierte) gelten dann nicht mehr.

**Einladungen** nimmt nur an, wessen E-Mail-Adresse Keycloak bestätigt hat (`email_verified` im ID-Token,
gespeichert bei jeder Anmeldung; `preferred_username` gilt nie als E-Mail-Adresse). Im Realm `kunden` sind
derzeit nur Konten aus der Google-Anmeldung bestätigt, weil Keycloak noch keine Mails verschickt (kein SMTP).
Wer sich mit E-Mail und Passwort registriert hat, sieht auf der Einladungsseite „Bitte mit Google anmelden
oder E-Mail-Adresse bestätigen“.

### Umgebung (Backend und Worker)

| Variable | Bedeutung |
|---|---|
| `LLM_PIPELINE_ENVIRONMENT` | `production` (prüft beim Start Schlüssel und Secrets) |
| `LLM_PIPELINE_DATABASE_URL` | Postgres-Verbindung |
| `LLM_PIPELINE_SECRET_KEY` | signiert Sitzungs- und state-Cookies, mindestens 32 Zeichen |
| `LLM_PIPELINE_ENCRYPTION_KEY` | Fernet-Schlüssel für Zugangsdaten von Zielsystemen und Postfächern |
| `LLM_PIPELINE_AUTH_MODE` | `oidc` |
| `LLM_PIPELINE_PUBLIC_BASE_URL` | `https://raum5.tech/inbound/app` – Redirect-URIs, Einladungslinks, Cookie-Pfad, erlaubter Origin |
| `LLM_PIPELINE_COOKIE_SECURE` | leer lassen (bei `https://` automatisch an) |
| `LLM_PIPELINE_OIDC_KUNDEN_ISSUER` | `https://raum5.tech/auth/realms/kunden` |
| `LLM_PIPELINE_OIDC_KUNDEN_CLIENT_ID` | `inbound` |
| `LLM_PIPELINE_OIDC_KUNDEN_CLIENT_SECRET` | Secret des Clients `inbound` |
| `LLM_PIPELINE_OIDC_STAFF_ISSUER` | `https://raum5.tech/auth/realms/raum5` |
| `LLM_PIPELINE_OIDC_STAFF_CLIENT_ID` | `inbound-staff` |
| `LLM_PIPELINE_OIDC_STAFF_CLIENT_SECRET` | Secret des Clients `inbound-staff` |
| `LLM_PIPELINE_SUPERADMIN_STAFF_SUBJECTS` | JSON-Liste der Keycloak-`sub` im Realm `raum5`, die Superadmin werden (empfohlen) |
| `LLM_PIPELINE_SUPERADMIN_STAFF_USERNAMES` | JSON-Liste der Benutzernamen im Realm `raum5`; Rückfall ohne `sub`-Liste, sonst zusätzliche Bedingung |
| `LLM_PIPELINE_TERMS_VERSION` | aktuelle Fassung der Nutzungsbedingungen (`2026-12-24`); eine neue Fassung muss jeder erneut akzeptieren |
| `LLM_PIPELINE_LLM_MODEL_IDS` | `["mock"]` – kein externer KI-Anbieter |
| `LLM_PIPELINE_LLM_DEFAULT_MODEL` | `mock` |
| `LLM_PIPELINE_DEMO_TARGET_BASE_URL` | `http://ticket_service:9000` |
| `LLM_PIPELINE_DEMO_TARGET_TOKEN` | gleiches Token wie `DEMO_TARGET_TOKEN` am `ticket_service` |
| `LLM_PIPELINE_ALLOW_PRIVATE_TARGETS` | `false` – Zielsysteme, Verbindungstests und Mail-Server (IMAP, POP3, SMTP) nur an öffentliche Adressen |
| `LLM_PIPELINE_MONITORING_EVENTS_DIR` | Ordner im Container für die Monitoring-Ereignisse, z. B. `/monitoring` |
| `DEMO_SEED` | `false` – keine Demo-Benutzer; Sandboxen entstehen bei der Anmeldung |
| `FORWARDED_ALLOW_IPS` | nur `backend`: Adressen, deren `X-Forwarded-For` Uvicorn glaubt (Netz des frontend-Containers) |

Optional, mit sinnvollen Standardwerten:

| Variable | Standard | Bedeutung |
|---|---|---|
| `LLM_PIPELINE_ACCESS_TOKEN_MINUTES` | `480` | Dauer der Sitzung |
| `LLM_PIPELINE_INVITE_DAYS` | `7` | Gültigkeit von Einladungslinks |
| `LLM_PIPELINE_MAX_JOBS_PER_DAY` | `200` | Vorgänge je Mandant und Tag |
| `LLM_PIPELINE_MAX_USE_CASES` | `10` | Use-Cases je Mandant |
| `LLM_PIPELINE_MAX_CONNECTORS` | `10` | Zielsysteme je Mandant |
| `LLM_PIPELINE_MAX_MAILBOXES` | `3` | Postfächer je Mandant |
| `LLM_PIPELINE_MAX_API_KEYS` | `5` | aktive API-Keys je Mandant |
| `LLM_PIPELINE_MAX_MEMBERS` | `10` | Mitglieder je Mandant |
| `LLM_PIPELINE_MAX_PENDING_INVITES` | `20` | offene Einladungen je Mandant |
| `LLM_PIPELINE_MAX_EMAIL_BYTES` | `100000` | Größe eines Mail-Texts |
| `LLM_PIPELINE_MAX_REQUEST_BYTES` | `1000000` | Größe einer Anfrage |
| `LLM_PIPELINE_RATE_LIMIT_AUTH_PER_MINUTE` | `30` | Anmeldeversuche je IP |
| `LLM_PIPELINE_RATE_LIMIT_INGEST_PER_MINUTE` | `60` | Einlieferungen je Mandant |
| `LLM_PIPELINE_RATE_LIMIT_DRY_RUN_PER_MINUTE` | `30` | Testläufe je Benutzer |
| `LLM_PIPELINE_RATE_LIMIT_RENDER_MAPPING_PER_MINUTE` | `120` | Mapping-Vorschauen je Benutzer |
| `LLM_PIPELINE_RATE_LIMIT_CONFIG_SAVES_PER_MINUTE` | `20` | neue Use-Cases und gespeicherte Konfigurationen je Mandant |
| `LLM_PIPELINE_RATE_LIMIT_FOLLOWUPS_PER_MINUTE` | `5` | gesendete Nachfrage-Mails je Mandant (Empfänger ist immer der Absender des Vorgangs) |
| `LLM_PIPELINE_RATE_LIMIT_REPLIES_PER_MINUTE` | `5` | Antworten je Mandant, die ins Postfach gelegt oder gesendet werden |
| `LLM_PIPELINE_RATE_LIMIT_REPLY_DRAFTS_PER_MINUTE` | `20` | Antwortentwürfe des Modells je Benutzer |
| `LLM_PIPELINE_RATE_LIMIT_MAILBOX_TESTS_PER_MINUTE` | `10` | Verbindungstests von Postfächern je Benutzer |
| `LLM_PIPELINE_MAIL_ACCESS_MODES` | `["read_only"]` | wählbare Zugriffsmodi für Postfächer; Entwürfe und Senden nur mit `["read_only","drafts","send_with_approval"]` |
| `LLM_PIPELINE_MAX_USE_CASE_VERSIONS` | `50` | Versionen je Use-Case; ältere ohne Vorgänge werden beim Speichern gelöscht |
| `LLM_PIPELINE_MAPPING_TIMEOUT_SECONDS` | `3` | Zeitlimit für das Rendern eines Mappings |
| `LLM_PIPELINE_MAPPING_MEMORY_MB` | `256` | Speichergrenze des Render-Prozesses (über dem Stand nach dem Start) |
| `LLM_PIPELINE_MAPPING_WORKERS` | `2` | Render-Prozesse je API- bzw. Worker-Prozess |
| `LLM_PIPELINE_RETENTION_JOB_DAYS` | `30` | Vorgänge löschen nach |
| `LLM_PIPELINE_RETENTION_AUDIT_DAYS` | `180` | Protokoll löschen nach |
| `LLM_PIPELINE_RETENTION_SANDBOX_INACTIVE_DAYS` | `90` | inaktive Sandboxen und Konten ohne Mandant löschen nach |
| `LLM_PIPELINE_RETENTION_INTERVAL_SECONDS` | `3600` | wie oft der Worker aufräumt |

Ein Superadmin kann Grenzen je Mandant in den Mandanten-Einstellungen unter `limits` überschreiben.

Mappings (Kunden-Vorlagen) rendern API und Worker nicht selbst, sondern in kleinen, langlebigen
Kindprozessen (`python -m backend.app.usecases.render_worker`): ohne Umgebungsvariablen der App (also ohne
Schlüssel), mit `RLIMIT_AS` und `RLIMIT_CPU` und einem harten Zeitlimit, nach dem das Kind getötet und neu
gestartet wird. Erlaubt sind nur `{{ … }}`-Ausdrücke mit festen Filtern und begrenzten Rechenoperationen
(Details in der README im Hauptordner).
Die Fristen stehen auch in den Datenschutzhinweisen und Nutzungsbedingungen (`frontend/public/`); wer sie
ändert, passt die Texte an und erhöht `LLM_PIPELINE_TERMS_VERSION`.

### Umgebung (frontend und ticket_service)

| Variable | Dienst | Bedeutung |
|---|---|---|
| `BASE_PATH` | `frontend` (Build-Argument) | `/inbound/app/` |
| `TRUSTED_PROXY` | `frontend` | Adresse oder CIDR des nginx von raum5.tech, wie der Container ihn sieht |
| `PUBLIC_BASE_URL` | `frontend` | öffentliche Adresse für die CSP; Compose setzt `LLM_PIPELINE_PUBLIC_BASE_URL` ein |
| `DEMO_TARGET_TOKEN` | `ticket_service` | Token für alle Anfragen außer `/health` |
| `DEMO_TARGET_RETENTION_DAYS` | `ticket_service` | Datensätze löschen nach (Standard `30`) |
| `DEMO_TARGET_MAX_RECORDS` | `ticket_service` | Datensätze je Mandant (Standard `500`), die ältesten fallen weg |
| `DEMO_TARGET_DB` | `ticket_service` | SQLite-Datei (im Image `/app/data/demo_target.sqlite3`) |
| `DEMO_TARGET_DATA` | `ticket_service` | alte JSON-Ablage; wird beim Start einmal übernommen (bis 20 MB) und umbenannt |

### Compose-Ergänzungen

```yaml
services:
  backend:
    extra_hosts: ["raum5.tech:<IP des nginx>"]   # Discovery, JWKS, Token-Endpunkt
    volumes:
      - /var/log/monitoring-inbound:/monitoring  # Ordner gehört uid 10001
  worker:
    volumes:
      - /var/log/monitoring-inbound:/monitoring
  frontend:
    build:
      args: { BASE_PATH: /inbound/app/ }
    ports: ["127.0.0.1:5173:5173"]              # nur für den nginx des Servers
```

Das Netz `egress` braucht in diesem Betrieb nur das Backend, und auch nur zum nginx von raum5.tech.
Worker und `mail_ingest` brauchen kein Internet, solange nur das Mock-Modell läuft und keine Postfächer
eingerichtet sind.

### Mail-Konten

Was für echte Postfächer (siehe README im Hauptordner, „Mail-Konten“) dazukommt:

1. `mail_ingest` starten und wie den Worker an den Monitoring-Ordner hängen
   (`/var/log/monitoring-inbound:/monitoring`); er schreibt `mail_poll` in `worker/events.log`.
2. Ausgehende Verbindungen zu den Mail-Servern erlauben: `mail_ingest` zu IMAP 993 bzw. POP3 995,
   `backend` zu IMAP 993 (Test, Entwürfe, Gesendet-Kopie), POP3 995 (Test) und SMTP 465/587 (Versand
   nach Freigabe, SMTP-Test). Der Worker braucht keine Mail-Server.
3. Für Entwürfe und Versand `LLM_PIPELINE_MAIL_ACCESS_MODES` erweitern (Standard: nur lesen).
   `LLM_PIPELINE_ENCRYPTION_KEY` muss gesetzt bleiben; ohne ihn lassen sich gespeicherte Passwörter
   nicht entschlüsseln (das Postfach meldet dann einen Fehler).
4. Modell für Postfächer: Ein lokaler Server (llama.cpp) über `LLM_PIPELINE_LLM_MODEL_OVERRIDES` und
   `LLM_PIPELINE_LLM_MODEL_IDS`; Compose reicht die Overrides nicht automatisch durch, weil ein leerer Wert
   den Start verhindert. Auf dem Server deshalb in `x-app-env` ergänzen. DeepSeek bräuchte
   `DEEPSEEK_API_KEY` (in Compose durchgereicht) und Ausgang zu `api.deepseek.com:443`; nur mit Testdaten.
5. Der Sammler des Monitorings muss `"v":2` für `mail_poll` und `mail_out` und `"v":3` für `guard`,
   `dlp_blocked` und `feed_update` annehmen
   ([MONITORING_EVENTS.md](../MONITORING_EVENTS.md)).
6. Rechtstexte anpassen (Datenschutzhinweise, Nutzungsbedingungen), bevor Postfächer für Mandanten
   freigeschaltet werden.

### Sicherheit der Eingänge

Details: [docs/sicherheit.md](../docs/sicherheit.md). Für den Betrieb wichtig:

| Variable | Standard | Bedeutung |
|---|---|---|
| `LLM_PIPELINE_MAIL_TENANT_IDS` | leer | Mandanten-IDs mit Postfächern; `["*"]` = alle (dann greifen die Schutzregeln unten) |
| `LLM_PIPELINE_MAIL_REQUIRE_VERIFIED_EMAIL` | `true` | neue Postfächer nur mit bestätigter E-Mail-Adresse (OIDC-Konten) |
| `LLM_PIPELINE_MAIL_AUTH_FAILURES_BEFORE_PAUSE` | `3` | falsche Passwörter, bis ein Postfach pausiert |
| `LLM_PIPELINE_MAIL_AUTH_FAILURES_PER_HOST_PER_DAY` | `10` | Fehlversuche je Mail-Server und Tag über alle Mandanten |
| `LLM_PIPELINE_TRUSTED_AUTHSERV_IDS` | leer | `authserv-id` des eigenen Mailservers für alle Postfächer (sonst je Postfach) |
| `LLM_PIPELINE_DNS_ENABLED` | `true` | DNS für DKIM, DMARC, BIMI … (Ausgang UDP/TCP 53 zum Resolver nötig) |
| `LLM_PIPELINE_DNS_RESOLVER` | leer | eigene Resolver, sonst der des Systems |
| `LLM_PIPELINE_SPAM_FEEDS_DIR` | `data/feeds` | Ablage der Sperrlisten (Volume, vom Feed-Job beschrieben) |
| `LLM_PIPELINE_DNSBL_ENABLED` | `false` | DNS-Sperrlisten (Spamhaus …) nur mit kommerzieller Lizenz einschalten |
| `LLM_PIPELINE_INJECTION_THRESHOLD` | `0.5` | Schwelle für Quarantäne bei Anweisungsversuchen |
| `LLM_PIPELINE_PSEUDONYMIZE_MODELS` | `external` | Pseudonymisierung vor allen nicht lokalen Modellen |
| `LLM_PIPELINE_MAPPING_MAX_MODEL_CHARS` | `2000` | Höchstlänge von Modelltexten im Mapping |
| `LLM_PIPELINE_FOUR_EYES_SANDBOX_EXCEPTION` | `false` | Vier-Augen-Prinzip auch in Sandboxen (Ausnahme nur für Vorführungen) |
| `LLM_PIPELINE_WORKER_STUCK_MINUTES` | `15` | ab dann gelten Vorgänge „in Arbeit“ als hängend und werden zurückgesetzt |
| `LLM_PIPELINE_OIDC_KUNDEN_BLOCKED_IDPS` | `["google"]` | gesperrte Anmeldewege im Realm `kunden` |
| `LLM_PIPELINE_LLM_DEFAULT_MODEL` | `mock` | Standardmodell; externe Modelle braucht eine Freigabe je Mandant |

Im Betrieb (`LLM_PIPELINE_ENVIRONMENT=production`) verweigert der Start `LLM_PIPELINE_LLM_RECORD_DIR` und
`LLM_PIPELINE_LLM_FALLBACK_TO_MOCK`.

Sperrlisten täglich aktualisieren, z. B. als systemd-Timer oder Compose-Job mit demselben Image:

```bash
docker compose run --rm worker python -m backend.app.security.feeds update
```

Ausgang dafür: HTTPS zu `dsi.ut-capitole.fr` und `raw.githubusercontent.com`. Der Job schreibt
`feed_update` ins Monitoring (`"v":3`).

### Monitoring

Siehe [MONITORING_EVENTS.md](../MONITORING_EVENTS.md). API und Worker (und `mail_ingest`, als `worker`)
schreiben nach `/var/log/monitoring-inbound/{api,worker}/events.log`; der Sammler fragt
`https://raum5.tech/inbound/app/api/health` ab.

### Aufräumen

Der Worker löscht stündlich nach den Fristen oben: alte Vorgänge, altes Protokoll, abgelaufene
Einladungen, inaktive Sandboxen und Konten ohne Mandant (Mandanten, die ein Superadmin angelegt hat,
sind ausgenommen). Das `ticket_service` löscht Datensätze nach 30 Tagen und hält je Mandant höchstens
500 Datensätze zu je höchstens 64 kB (auch der Demo-Konnektor und der Verbindungstest schicken höchstens
64 kB); Listen liefert es seitenweise (höchstens 100). Datenbank-Sicherungen müssen zu diesen Fristen passen
(siehe „Sicherung“ unten und die Datenschutzhinweise).

## Updates, Skalierung, Sicherung

```bash
git pull && docker compose up -d --build
```

Die Migrationen laufen beim Start des Backends automatisch.

```bash
docker compose up -d --scale worker=3
```

Mehrere Worker teilen sich die Jobs über `SKIP LOCKED`.

```bash
docker compose exec postgres pg_dump -U inbound inbound > backup.sql
```

Die Datenschutzhinweise (Abschnitt 10, „Datensicherungen“) sagen den Nutzern zu, was gesichert wird; die
Sicherung des Servers muss dazu passen:

- Nächtlich mit restic, verschlüsselt, nur Konto- und Konfigurationsdaten (Mandanten, Benutzer,
  Mitgliedschaften, Einladungen, Use-Cases mit Versionen, Konnektoren, API-Keys, Postfächer). Vorgänge,
  Extraktionen, Zustellungen, Korrekturen und das Protokoll werden **nicht** gesichert.
- Aufbewahrung: 7 tägliche, 5 wöchentliche, 12 monatliche Stände (höchstens etwa 13 Monate).
- Vollständige Kopie der Datenbank vor jedem Update, nach 7 Tagen gelöscht.
- Nach dem Einspielen einer Sicherung zwischenzeitlich gelöschte Daten erneut löschen.

Wer daran etwas ändert, passt `frontend/public/datenschutz.html` mit an.

## Logs und Fehlersuche

```bash
docker compose logs -f backend worker
```

```bash
docker compose exec backend python -m alembic -c backend/alembic.ini current
```

Fehlgeschlagene Jobs und Zustellungen stehen im Admin-Frontend im „Posteingang“ und lassen sich dort neu
anstoßen.

## Lokale Entwicklung

Für die Entwicklung ist Docker nicht nötig. `scripts/dev.sh` startet alles mit SQLite und Hot-Reload,
siehe die README im Hauptordner.
