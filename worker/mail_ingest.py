"""Mail-Eingang: fragt alle aktiven Postfächer (IMAP oder POP3) aller Mandanten ab, nur lesend.

Postfächer werden im Admin-Frontend angelegt (Zugangsdaten verschlüsselt in der DB).
Jedes Postfach merkt sich, bis wohin es gelesen hat (sync_cursor); doppelte Mails erkennt die
Pipeline zusätzlich an (Postfach, Message-ID).

Abgerufen werden nur Postfächer freigeschalteter Mandanten (LLM_PIPELINE_MAIL_TENANT_IDS).
"""
from __future__ import annotations

import logging
import signal
import sys
import threading
from datetime import timedelta
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parents[1]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from sqlmodel import select  # noqa: E402

from backend.app.config import settings  # noqa: E402
from backend.app.db import Mailbox, get_session, init_db, utcnow  # noqa: E402
from backend.app.llm.setup import initialize_models  # noqa: E402
from backend.app.services.mail import poll_mailbox  # noqa: E402

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s mail-ingest: %(message)s")
logger = logging.getLogger("mail-ingest")
TICK_SECONDS = 10


def due_mailboxes() -> list[int]:
    now = utcnow()
    with get_session() as session:
        boxes = session.exec(select(Mailbox).where(Mailbox.active == True)).all()  # noqa: E712
        return [
            b.id
            for b in boxes
            if settings.mail_allowed_for(b.tenant_id)
            and (b.last_polled_at is None or b.last_polled_at + timedelta(seconds=b.poll_interval_seconds) <= now)
        ]


def main() -> None:
    init_db()
    initialize_models()
    stop = threading.Event()
    signal.signal(signal.SIGTERM, lambda *_: stop.set())
    signal.signal(signal.SIGINT, lambda *_: stop.set())
    logger.info("Mail-Eingang gestartet")
    while not stop.is_set():
        try:
            for mailbox_id in due_mailboxes():
                with get_session() as session:
                    mailbox = session.get(Mailbox, mailbox_id)
                    if mailbox and mailbox.active:
                        poll_mailbox(session, mailbox)
        except Exception:  # noqa: BLE001
            logger.exception("Unerwarteter Fehler im Mail-Eingang")
        stop.wait(TICK_SECONDS)


if __name__ == "__main__":
    main()
