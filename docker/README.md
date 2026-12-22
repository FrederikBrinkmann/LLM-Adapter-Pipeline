# Betrieb mit Docker

## Dienste

| Dienst | Aufgabe | Erreichbar |
|---|---|---|
| `frontend` | Admin-Frontend (nginx), leitet `/api` an das Backend weiter | Port 5173 |
| `ticket_frontend` | Demo-Zielsystem-UI, leitet `/api` an `ticket_service` weiter | Port 5174 |
| `backend` | FastAPI; führt beim Start die Migrationen aus und legt optional die Demo an | intern |
| `worker` | verarbeitet Jobs und Zustellungen, skalierbar | intern + Internet |
| `mail_ingest` | ruft die IMAP-Postfächer der Mandanten ab | intern + Internet |
| `ticket_service` | Demo-Zielsystem | intern |
| `postgres` | Datenbank | intern |
| `ollama` | lokale Modelle, nur mit `--profile with-ollama` | intern |

Das Netz `internal` hat keinen Zugang nach außen. Internet bekommen nur `backend`, `worker` und
`mail_ingest`, über das Netz `egress`: Sie rufen LLM-APIs, IMAP-Server und Kundensysteme auf.

## Start

```bash
cp .env.example .env
```

In der `.env` diese drei Werte setzen:
- `POSTGRES_PASSWORD`
- `LLM_PIPELINE_SECRET_KEY`
- `LLM_PIPELINE_ENCRYPTION_KEY`

Die Befehle zum Erzeugen stehen in der Datei.

```bash
docker compose up -d --build
docker compose ps
docker compose exec backend cat /app/data/demo_credentials.txt
```

- **Ohne API-Key:** In der `.env` `DEMO_SEED_MODEL=mock` setzen. Dann nutzen die Demo-Use-Cases das Mock-Modell mit aufgezeichneten Antworten.
- **Feste Passwörter für die Vorführung:** `DEMO_ADMIN_PASSWORD` und `DEMO_SUPERADMIN_PASSWORD` setzen.
- **Ohne automatischen Seed:** `DEMO_SEED=false`. Den ersten Superadmin legst du dann einmal mit `docker compose exec backend python scripts/seed_demo.py` an. Das legt auch den Demo-Mandanten an, den du danach unter „Mandanten“ deaktivieren kannst.

## Hinter einem Reverse Proxy

Beide Oberflächen sind einfache HTTP-Server. Ein vorgeschaltetes nginx, Caddy oder Traefik übernimmt
TLS und leitet etwa `inbound.example.de` auf Port 5173 weiter. Die API ist dann unter
`https://inbound.example.de/api` erreichbar, auch für `POST /api/ingest` mit API-Key. CORS-Freigaben
sind nicht nötig, weil Oberfläche und API denselben Ursprung haben.

Die Ports lassen sich mit `ADMIN_PORT` und `DEMO_UI_PORT` in der `.env` ändern.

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
