#!/bin/sh
# api: Migrationen, optional Demo-Seed, dann Uvicorn. worker / mail: Hintergrunddienste.
set -e
case "${1:-api}" in
  api)
    (cd /app/backend && python -m alembic -c alembic.ini upgrade head)
    if [ "${DEMO_SEED:-false}" = "true" ]; then
      python scripts/seed_demo.py ${DEMO_SEED_MODEL:+--model "$DEMO_SEED_MODEL"}
    fi
    exec uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 --proxy-headers --forwarded-allow-ips='*'
    ;;
  worker) exec python -m worker.run_worker ;;
  mail) exec python -m worker.mail_ingest ;;
  *) exec "$@" ;;
esac
