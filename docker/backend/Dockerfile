# Ein Image für API, Worker und Mail-Ingest (nur der Startbefehl unterscheidet sich)
FROM python:3.12-slim

WORKDIR /app
ENV PYTHONPATH=/app PYTHONUNBUFFERED=1 PIP_NO_CACHE_DIR=1

COPY backend/requirements.txt ./requirements.txt
RUN pip install -r requirements.txt

COPY backend/ ./backend/
COPY worker/ ./worker/
COPY scripts/seed_demo.py ./scripts/seed_demo.py
COPY docker/backend/entrypoint.sh /entrypoint.sh
RUN chmod +x /entrypoint.sh && mkdir -p /app/data \
    && useradd --uid 10001 --no-create-home app && chown -R app /app/data
USER app

EXPOSE 8000
ENTRYPOINT ["/entrypoint.sh"]
CMD ["api"]
