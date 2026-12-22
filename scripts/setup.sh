#!/usr/bin/env bash
# Einmalige Einrichtung für die lokale Entwicklung: Python-Umgebung und Node-Pakete.
set -euo pipefail
ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT"
PYTHON_BIN="${PYTHON_BIN:-python3}"

[[ -d .venv ]] || "$PYTHON_BIN" -m venv .venv
.venv/bin/pip install --disable-pip-version-check -q -r requirements-dev.txt
for dir in frontend ticket_frontend; do
  (cd "$dir" && npm ci --no-audit --no-fund)
done
[[ -f .env ]] || { cp .env.example .env; echo "[info] .env aus .env.example angelegt."; }
echo "[ok] Fertig. Start mit: scripts/dev.sh"
