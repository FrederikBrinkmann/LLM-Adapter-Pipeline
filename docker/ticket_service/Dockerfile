# Demo-Zielsystem: steht für das System des Kunden
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1
# Feste Versionen mit Hashes (ticket_service/requirements.lock, erzeugt aus ticket_service/requirements.txt)
COPY ticket_service/requirements.lock ./requirements.lock
RUN pip install --no-deps --require-hashes -r requirements.lock
COPY ticket_service/ ./ticket_service/
RUN mkdir -p /app/data && useradd --uid 10001 --no-create-home app && chown -R app /app/data
USER app
# Datensätze in SQLite; eine alte JSON-Ablage wird beim ersten Start übernommen und umbenannt
ENV DEMO_TARGET_DB=/app/data/demo_target.sqlite3 DEMO_TARGET_DATA=/app/data/demo_target.json

EXPOSE 9000
CMD ["uvicorn", "ticket_service.main:app", "--host", "0.0.0.0", "--port", "9000"]
