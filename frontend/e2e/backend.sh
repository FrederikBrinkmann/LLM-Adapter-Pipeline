#!/usr/bin/env bash
# Backend für die E2E-Tests: frische SQLite-Datenbank, Anmeldung mit Passwort, Mock-Modell, Demo-Seed
# und Demo-Daten für die Sicherheitsfunktionen (scripts/seed_security_demo.py).
# Wird von playwright.config.ts gestartet; läuft ohne Docker, Keycloak und Netz.
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../.." && pwd)"
cd "$ROOT"
PY="${E2E_PYTHON:-$ROOT/.venv/bin/python}"
DB_DIR="$(mktemp -d "${TMPDIR:-/tmp}/ilab-e2e-XXXXXX")"

export LLM_PIPELINE_DATABASE_URL="sqlite:///$DB_DIR/e2e.db"
export LLM_PIPELINE_AUTH_MODE=password
export LLM_PIPELINE_PUBLIC_BASE_URL="http://127.0.0.1:${E2E_UI_PORT:-5180}"
export LLM_PIPELINE_COOKIE_SECURE=false
export LLM_PIPELINE_SECRET_KEY="e2e-nur-lokal-nicht-geheim-0123456789"
export LLM_PIPELINE_LLM_MODEL_IDS='["mock"]'
export LLM_PIPELINE_LLM_DEFAULT_MODEL=mock
export LLM_PIPELINE_SMTP_HOST=
export LLM_PIPELINE_MONITORING_EVENTS_DIR=
# Feste Passwörter nur für diese Wegwerf-Datenbank (siehe e2e/smoke.spec.ts)
export DEMO_ADMIN_PASSWORD="${E2E_ADMIN_PASSWORD:-e2e-admin-passwort}"
export DEMO_SUPERADMIN_PASSWORD="${E2E_SUPERADMIN_PASSWORD:-e2e-superadmin-passwort}"
export DEMO_REVIEWER_PASSWORD="${E2E_REVIEWER_PASSWORD:-e2e-pruefer-passwort}"
export LLM_PIPELINE_MAIL_TENANT_IDS='["*"]'

(cd backend && "$PY" -m alembic -c alembic.ini upgrade head >/dev/null)
"$PY" scripts/seed_demo.py --model mock >/dev/null
# Postfächer mit TLS, echte Absender-Prüfung, Quarantäne, Spam, Bankdaten-Änderung, S/MIME (lokal nachgebildet)
"$PY" scripts/seed_security_demo.py >/dev/null 2>&1
trap 'rm -rf "$DB_DIR"' EXIT
exec "$PY" -m uvicorn backend.app.main:app --host 127.0.0.1 --port "${E2E_API_PORT:-8010}"
