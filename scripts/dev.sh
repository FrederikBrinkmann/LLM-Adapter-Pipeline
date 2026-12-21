#!/usr/bin/env bash
# Startet die komplette Demo lokal ohne Docker:
#   Backend :8000, Worker, Mail-Ingest, Demo-Zielsystem :9000, Admin :5173 (Demo-UI unter /ziel/, Vite :5174)
# Datenbank: SQLite unter data/dev.db (ein anderes Ziel über LLM_PIPELINE_DATABASE_URL).
# Ohne LLM_PIPELINE_OPENAI_API_KEY läuft alles mit dem Mock-Modell und den aufgezeichneten Antworten.
#
#   scripts/dev.sh            # alles starten
#   scripts/dev.sh --no-ui    # nur Backend-Dienste (Frontends separat mit npm run dev)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"

[[ -d .venv ]] || { echo "[fehler] .venv fehlt: python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt" >&2; exit 1; }
PY="$ROOT/.venv/bin/python"

if [[ -f .env ]]; then set -a; source .env; set +a; fi
mkdir -p data
export PYTHONUNBUFFERED=1
export LLM_PIPELINE_DATABASE_URL="${LLM_PIPELINE_DATABASE_URL:-sqlite:///$ROOT/data/dev.db}"
export LLM_PIPELINE_DEMO_TARGET_BASE_URL="${LLM_PIPELINE_DEMO_TARGET_BASE_URL:-http://127.0.0.1:9000}"
# Backend und Demo-Zielsystem nutzen dasselbe Token (leer = ohne Token, nur lokal)
export LLM_PIPELINE_DEMO_TARGET_TOKEN="${LLM_PIPELINE_DEMO_TARGET_TOKEN:-${DEMO_TARGET_TOKEN:-}}"
export DEMO_TARGET_TOKEN="${LLM_PIPELINE_DEMO_TARGET_TOKEN}"
# Lokal: Anmeldung mit Passwort, Cookies ohne https
export LLM_PIPELINE_AUTH_MODE="${LLM_PIPELINE_AUTH_MODE:-password}"
export LLM_PIPELINE_PUBLIC_BASE_URL="${LLM_PIPELINE_PUBLIC_BASE_URL:-http://localhost:5173}"
if [[ -z "${LLM_PIPELINE_OPENAI_API_KEY:-${OPENAI_API_KEY:-}}" ]]; then
  export LLM_PIPELINE_LLM_DEFAULT_MODEL="${LLM_PIPELINE_LLM_DEFAULT_MODEL:-mock}"
  SEED_MODEL="--model mock"
  echo "[info] Kein LLM_PIPELINE_OPENAI_API_KEY: Demo läuft mit dem Mock-Modell."
else
  SEED_MODEL=""
fi

echo "[info] Datenbank migrieren …"
(cd backend && "$PY" -m alembic -c alembic.ini upgrade head >/dev/null)
"$PY" scripts/seed_demo.py $SEED_MODEL

PIDS=()
cleanup() { echo; echo "[info] Beende Dienste …"; kill "${PIDS[@]}" 2>/dev/null || true; wait 2>/dev/null || true; }
trap cleanup EXIT INT TERM

start() { local name="$1"; shift; "$@" > >(sed "s/^/[$name] /") 2>&1 & PIDS+=($!); }

start target "$PY" -m uvicorn ticket_service.main:app --port 9000
start api "$PY" -m uvicorn backend.app.main:app --port 8000 --reload --reload-dir backend
start worker "$PY" -m worker.run_worker
start mail "$PY" -m worker.mail_ingest

if [[ "${1:-}" != "--no-ui" ]]; then
  for dir in frontend ticket_frontend; do
    [[ -d "$dir/node_modules" ]] || (cd "$dir" && npm install --no-audit --no-fund >/dev/null)
  done
  start admin npm --prefix frontend run dev -- --strictPort
  start demo npm --prefix ticket_frontend run dev -- --strictPort
  echo "[info] Admin:          http://localhost:5173"
  echo "[info] Demo-Zielsystem: http://localhost:5173/ziel/"
fi
echo "[info] API:            http://localhost:8000/docs"
echo "[info] Zugangsdaten:   data/demo_credentials.txt"
wait
