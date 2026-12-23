"""Worker: verarbeitet Vorgänge und Zustellungen.

Mehrere Worker dürfen parallel laufen: Jobs und Zustellungen werden mit
SELECT ... FOR UPDATE SKIP LOCKED geholt (Postgres). Fehler werden mit Backoff
wiederholt, nach der letzten Wiederholung gilt der Vorgang als fehlgeschlagen.

Nebenbei: Aufbewahrungsfristen durchsetzen (stündlich), einmal pro Minute die Länge der
Warteschlange ans Monitoring melden und hängengebliebene Jobs und Zustellungen zurückholen
(LLM_PIPELINE_WORKER_STUCK_MINUTES).
"""
from __future__ import annotations

import asyncio
import logging
import signal
import sys
import time
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sqlalchemy import func  # noqa: E402
from sqlmodel import select  # noqa: E402

from backend.app import monitoring  # noqa: E402
from backend.app.config import settings  # noqa: E402
from backend.app.db import (  # noqa: E402
    Delivery,
    DeliveryStatus,
    Job,
    JobStatus,
    as_utc,
    get_session,
    init_db,
    utcnow,
)
from backend.app.llm.setup import initialize_models  # noqa: E402
from backend.app.services.jobs import (  # noqa: E402
    acquire_next_delivery,
    acquire_next_job,
    process_delivery,
    process_job,
    recover_stuck,
)
from backend.app.services.retention import run_retention  # noqa: E402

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


def queue_stats() -> tuple[int, int]:
    """Wartende Jobs und Zustellungen und das Alter des ältesten Eintrags in Sekunden."""
    with get_session() as session:
        jobs = session.exec(
            select(func.count(), func.min(Job.created_at)).where(Job.status == JobStatus.QUEUED)
        ).one()
        deliveries = session.exec(
            select(func.count(), func.min(Delivery.created_at)).where(Delivery.status == DeliveryStatus.PENDING)
        ).one()
    pending = int(jobs[0] or 0) + int(deliveries[0] or 0)
    oldest = [as_utc(v) for v in (jobs[1], deliveries[1]) if v is not None]
    oldest_s = int((utcnow() - min(oldest)).total_seconds()) if oldest else 0
    return pending, max(oldest_s, 0)


def emit_queue() -> None:
    pending, oldest_s = queue_stats()
    monitoring.emit("worker", "queue", pending=pending, oldest_s=oldest_s)


def retention_once() -> None:
    with get_session() as session:
        run_retention(session)


def recover_once() -> None:
    with get_session() as session:
        recover_stuck(session)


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
    next_queue = 0.0
    next_retention = time.monotonic() + 30  # kurz nach dem Start, dann im Intervall
    next_recover = 0.0
    while not stop.is_set():
        now = time.monotonic()
        try:
            if settings.monitoring_events_dir and now >= next_queue:
                next_queue = now + 60
                await asyncio.to_thread(emit_queue)
            if now >= next_recover:
                next_recover = now + 60
                await asyncio.to_thread(recover_once)
            if now >= next_retention:
                next_retention = now + settings.retention_interval_seconds
                await asyncio.to_thread(retention_once)
        except Exception:  # noqa: BLE001
            logger.exception("Fehler bei Aufbewahrung oder Monitoring")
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
