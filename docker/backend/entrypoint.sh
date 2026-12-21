#!/bin/sh
# api: Migrationen, optional Demo-Seed, dann Uvicorn. worker / mail: Hintergrunddienste.
set -e
case "${1:-api}" in
  api)
    (cd /app/backend && python -m alembic -c alembic.ini upgrade head)
    if [ "${DEMO_SEED:-false}" = "true" ]; then
      python scripts/seed_demo.py ${DEMO_SEED_MODEL:+--model "$DEMO_SEED_MODEL"}
    fi
    # X-Forwarded-For nur vom frontend-Container (nginx) übernehmen; der setzt genau eine geprüfte Adresse.
    # Zugriffe protokolliert die App selbst (ohne IP und ohne Query), daher kein Uvicorn-Access-Log.
    exec uvicorn backend.app.main:app --host 0.0.0.0 --port 8000 \
      --proxy-headers --forwarded-allow-ips="${FORWARDED_ALLOW_IPS:-127.0.0.1}" \
      --no-access-log --no-server-header
    ;;
  worker) exec python -m worker.run_worker ;;
  mail) exec python -m worker.mail_ingest ;;
  *) exec "$@" ;;
esac
