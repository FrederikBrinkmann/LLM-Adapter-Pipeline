"""Worker: verarbeitet Vorgänge und Zustellungen.

Mehrere Worker dürfen parallel laufen: Jobs und Zustellungen werden mit
SELECT ... FOR UPDATE SKIP LOCKED geholt (Postgres). Fehler werden mit Backoff
wiederholt, nach der letzten Wiederholung gilt der Vorgang als fehlgeschlagen.
"""
from __future__ import annotations

import asyncio
import logging
import signal
import sys
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from backend.app.config import settings  # noqa: E402
from backend.app.db import get_session, init_db  # noqa: E402
from backend.app.llm.setup import initialize_models  # noqa: E402
from backend.app.services.jobs import (  # noqa: E402
    acquire_next_delivery,
    acquire_next_job,
    process_delivery,
    process_job,
)

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s worker: %(message)s")
logger = logging.getLogger("worker")


async def run_once() -> bool:
    """Bearbeitet höchstens einen Job und eine Zustellung. Liefert True, wenn es Arbeit gab."""
    worked = False
    with get_session() as session:
        job = acquire_next_job(session)
        if job is not None:
            worked = True
            logger.info("Job %s (Use-Case %s, Modell %s), Versuch %s", job.id, job.use_case_id, job.model_id, job.attempts)
            job = await process_job(session, job)
            logger.info("Job %s -> %s", job.id, job.status.value)
    with get_session() as session:
        delivery = acquire_next_delivery(session)
        if delivery is not None:
            worked = True
            delivery = await process_delivery(session, delivery)
            logger.info("Zustellung %s (Job %s) -> %s", delivery.id, delivery.job_id, delivery.status.value)
    return worked


async def main() -> None:
    init_db()
    initialize_models()
    stop = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, stop.set)
        except NotImplementedError:  # pragma: no cover - Windows
            pass
    logger.info("Worker gestartet (Abfrage alle %ss)", settings.worker_poll_interval)
    while not stop.is_set():
        try:
            worked = await run_once()
        except Exception:  # noqa: BLE001 - der Worker darf nie ganz aussteigen
            logger.exception("Unerwarteter Fehler im Worker")
            worked = False
        if not worked:
            try:
                await asyncio.wait_for(stop.wait(), timeout=settings.worker_poll_interval)
            except asyncio.TimeoutError:
                pass
    logger.info("Worker beendet")


if __name__ == "__main__":
    asyncio.run(main())
