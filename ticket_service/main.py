"""Demo-Zielsystem: nimmt Datensätze beliebiger Form entgegen (Tickets, Leads, Aufträge).

Damit sieht man in der Demo, wie ein Vorgang im Ticketsystem, CRM oder ERP ankommt.
Sammlungen entstehen beim ersten Datensatz. Der Header Idempotency-Key verhindert Dubletten.

Der Dienst ist nur im internen Netz erreichbar. Mit DEMO_TARGET_TOKEN verlangt er das Token bei
jeder Anfrage außer /health; die öffentliche Oberfläche fragt über das Backend an, das Anmeldung
und Mandant prüft. Jede Anfrage nennt den Namensraum eines Mandanten (tenant), es gibt keine
mandantenübergreifenden Abfragen.

Grenzen, damit der Dienst mit wenig Speicher auskommt:
- Datensätze liegen in SQLite (DEMO_TARGET_DB), nicht im Arbeitsspeicher
- ein Datensatz höchstens 64 kB JSON, höchstens 50 Notizen
- je Namensraum höchstens DEMO_TARGET_MAX_RECORDS (Standard 500), die ältesten fallen weg
- Listen seitenweise (limit höchstens 100)
- Datensätze älter als DEMO_TARGET_RETENTION_DAYS (Standard 30) werden gelöscht

Eine alte JSON-Ablage (DEMO_TARGET_DATA) wird beim Start einmal übernommen, wenn sie höchstens
20 MB groß ist, und danach umbenannt; eine größere wird nur umbenannt.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import re
import sqlite3
import threading
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

_DATA_DIR = Path(__file__).resolve().parent.parent / "data"
TOKEN = os.environ.get("DEMO_TARGET_TOKEN") or None
RETENTION_DAYS = int(os.environ.get("DEMO_TARGET_RETENTION_DAYS", "30"))
MAX_RECORDS = int(os.environ.get("DEMO_TARGET_MAX_RECORDS", "500"))
MAX_PAYLOAD_BYTES = 64_000
MAX_NOTES = 50
MAX_LEGACY_BYTES = 20_000_000
PAGE_DEFAULT, PAGE_MAX = 50, 100
STATUSES = ["neu", "in_bearbeitung", "wartet", "erledigt"]
TENANT = r"^[A-Za-z0-9_-]{1,64}$"
COLLECTION_RE = re.compile(r"[a-z][a-z0-9_]{1,40}")
logger = logging.getLogger("demo-target")
if TOKEN is None:
    logger.warning("DEMO_TARGET_TOKEN ist nicht gesetzt: nur für lokale Entwicklung geeignet")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _cutoff() -> str:
    return (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat()


SCHEMA = """
CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant TEXT NOT NULL,
    collection TEXT NOT NULL,
    status TEXT NOT NULL,
    idempotency_key TEXT,
    data TEXT NOT NULL,
    notes TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS ix_records_scope ON records (tenant, collection, id);
CREATE INDEX IF NOT EXISTS ix_records_created ON records (created_at);
CREATE UNIQUE INDEX IF NOT EXISTS ux_records_key ON records (tenant, idempotency_key)
    WHERE idempotency_key IS NOT NULL;
"""


def _row(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"], "tenant": row["tenant"], "collection": row["collection"], "status": row["status"],
        "idempotency_key": row["idempotency_key"], "data": json.loads(row["data"]),
        "notes": json.loads(row["notes"]), "created_at": row["created_at"], "updated_at": row["updated_at"],
    }


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        path.parent.mkdir(parents=True, exist_ok=True)
        self.db = sqlite3.connect(str(path), check_same_thread=False, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)

    def close(self) -> None:
        with self.lock:
            self.db.close()

    # Pflege --------------------------------------------------------------------------------
    def prune(self) -> int:
        """Löscht Datensätze, die älter als die Aufbewahrungsfrist sind."""
        with self.lock:
            return self.db.execute("DELETE FROM records WHERE created_at < ?", (_cutoff(),)).rowcount

    def _cap(self, tenant: str) -> None:
        self.db.execute(
            "DELETE FROM records WHERE tenant = ? AND id NOT IN "
            "(SELECT id FROM records WHERE tenant = ? ORDER BY id DESC LIMIT ?)",
            (tenant, tenant, MAX_RECORDS),
        )

    def import_legacy(self, path: Path) -> int:
        """Übernimmt eine alte JSON-Ablage einmal (mit allen Grenzen) und benennt sie um."""
        if not path.is_file():
            return 0
        imported = 0
        try:
            if path.stat().st_size > MAX_LEGACY_BYTES:
                logger.warning("Alte Ablage %s ist zu groß und wird nicht übernommen", path.name)
                path.replace(path.with_suffix(".zu-gross"))
                return 0
            records = json.loads(path.read_text(encoding="utf-8")).get("records", [])
            cutoff = _cutoff()
            with self.lock:
                for record in records[-(MAX_RECORDS * 20):]:
                    if not isinstance(record, dict) or str(record.get("created_at", "")) < cutoff:
                        continue
                    data = json.dumps(record.get("data", {}), ensure_ascii=False)
                    if len(data.encode("utf-8")) > MAX_PAYLOAD_BYTES:
                        continue
                    self.db.execute(
                        "INSERT OR IGNORE INTO records (tenant, collection, status, idempotency_key, data, notes,"
                        " created_at, updated_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                        (str(record.get("tenant", ""))[:64], str(record.get("collection", ""))[:41],
                         str(record.get("status", "neu"))[:40], record.get("idempotency_key"), data,
                         json.dumps(list(record.get("notes") or [])[-MAX_NOTES:], ensure_ascii=False),
                         str(record.get("created_at")), str(record.get("updated_at") or record.get("created_at"))),
                    )
                    imported += 1
                for (tenant,) in self.db.execute("SELECT DISTINCT tenant FROM records").fetchall():
                    self._cap(tenant)
            path.replace(path.with_suffix(".uebernommen"))
        except (OSError, ValueError, AttributeError, sqlite3.Error) as exc:
            logger.warning("Alte Ablage nicht übernommen (%s)", exc.__class__.__name__)
        return imported

    # Lesen ---------------------------------------------------------------------------------
    def collections(self, tenant: str) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(
                "SELECT collection, COUNT(*) FROM records WHERE tenant = ? GROUP BY collection ORDER BY collection",
                (tenant,),
            ).fetchall()
        return [{"name": name, "count": count} for name, count in rows]

    def records(self, tenant: str, collection: str, limit: int, offset: int) -> list[dict[str, Any]]:
        with self.lock:
            rows = self.db.execute(
                "SELECT * FROM records WHERE tenant = ? AND collection = ? ORDER BY id DESC LIMIT ? OFFSET ?",
                (tenant, collection, limit, offset),
            ).fetchall()
        return [_row(r) for r in rows]

    def get(self, tenant: str, collection: str, record_id: int) -> dict[str, Any] | None:
        with self.lock:
            row = self.db.execute(
                "SELECT * FROM records WHERE id = ? AND tenant = ? AND collection = ?", (record_id, tenant, collection)
            ).fetchone()
        return _row(row) if row else None

    # Schreiben -------------------------------------------------------------------------------
    def create(self, tenant: str, collection: str, data: str, key: str | None) -> tuple[dict, bool]:
        with self.lock:
            if key:
                row = self.db.execute(
                    "SELECT * FROM records WHERE tenant = ? AND idempotency_key = ?", (tenant, key)
                ).fetchone()
                if row:
                    return _row(row), False
            now = _now()
            self.db.execute("BEGIN IMMEDIATE")
            try:
                cursor = self.db.execute(
                    "INSERT INTO records (tenant, collection, status, idempotency_key, data, notes, created_at,"
                    " updated_at) VALUES (?, ?, 'neu', ?, ?, '[]', ?, ?)",
                    (tenant, collection, key, data, now, now),
                )
                self._cap(tenant)
                self.db.execute("COMMIT")
            except sqlite3.Error:
                self.db.execute("ROLLBACK")
                raise
            row = self.db.execute("SELECT * FROM records WHERE id = ?", (cursor.lastrowid,)).fetchone()
            return _row(row), True

    def update(self, tenant: str, collection: str, record_id: int, status: str | None, note: str | None) -> dict:
        with self.lock:
            row = self.db.execute(
                "SELECT * FROM records WHERE id = ? AND tenant = ? AND collection = ?", (record_id, tenant, collection)
            ).fetchone()
            if row is None:
                raise KeyError(record_id)
            notes = json.loads(row["notes"])
            if note:
                notes = [*notes, {"text": note, "at": _now()}][-MAX_NOTES:]
            self.db.execute(
                "UPDATE records SET status = ?, notes = ?, updated_at = ? WHERE id = ?",
                (status or row["status"], json.dumps(notes, ensure_ascii=False), _now(), record_id),
            )
            return _row(self.db.execute("SELECT * FROM records WHERE id = ?", (record_id,)).fetchone())

    def clear(self, tenant: str) -> int:
        with self.lock:
            return self.db.execute("DELETE FROM records WHERE tenant = ?", (tenant,)).rowcount


_store: Store | None = None
_store_lock = threading.Lock()


def get_store() -> Store:
    """Öffnet die Ablage beim ersten Zugriff (Pfade aus der Umgebung, damit Tests eigene nutzen)."""
    global _store
    with _store_lock:
        if _store is None:
            db_path = Path(os.environ.get("DEMO_TARGET_DB", _DATA_DIR / "demo_target.sqlite3"))
            store = Store(db_path)
            legacy = os.environ.get("DEMO_TARGET_DATA")
            if legacy:
                store.import_legacy(Path(legacy))
            store.prune()
            _store = store
        return _store


def reset_store() -> None:
    global _store
    with _store_lock:
        if _store is not None:
            _store.close()
        _store = None


def check_token(authorization: Optional[str] = Header(default=None)) -> None:
    if TOKEN and not hmac.compare_digest(authorization or "", f"Bearer {TOKEN}"):
        raise HTTPException(401, "Token fehlt oder ist falsch")


@asynccontextmanager
async def lifespan(_: FastAPI):
    get_store()  # alte Ablage übernehmen und Frist durchsetzen, bevor Anfragen kommen
    yield


app = FastAPI(title="Inbound Lab Demo-Zielsystem", version="4.0", docs_url=None, redoc_url=None, openapi_url=None,
              lifespan=lifespan)
Protected = [Depends(check_token)]


class RecordUpdate(BaseModel):
    status: Optional[str] = Field(default=None, max_length=40)
    note: Optional[str] = Field(default=None, max_length=2000)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/collections", dependencies=Protected)
def collections(tenant: str = Query(pattern=TENANT)) -> list[dict]:
    return get_store().collections(tenant)


@app.get("/collections/{collection}/records", dependencies=Protected)
def list_records(
    collection: str,
    tenant: str = Query(pattern=TENANT),
    limit: int = Query(default=PAGE_DEFAULT, ge=1, le=PAGE_MAX),
    offset: int = Query(default=0, ge=0, le=100_000),
) -> list[dict]:
    return get_store().records(tenant, collection, limit, offset)


async def _read_limited(request: Request) -> bytes:
    length = request.headers.get("content-length")
    if length is not None and (not length.isdigit() or int(length) > MAX_PAYLOAD_BYTES):
        raise HTTPException(413, f"Datensatz zu groß (höchstens {MAX_PAYLOAD_BYTES // 1000} kB)")
    body = bytearray()
    async for chunk in request.stream():
        body += chunk
        if len(body) > MAX_PAYLOAD_BYTES:
            raise HTTPException(413, f"Datensatz zu groß (höchstens {MAX_PAYLOAD_BYTES // 1000} kB)")
    return bytes(body)


@app.post("/collections/{collection}/records", status_code=201, dependencies=Protected)
async def create_record(
    collection: str,
    request: Request,
    idempotency_key: Optional[str] = Header(default=None, max_length=200),
    x_tenant: Optional[str] = Header(default=None, pattern=TENANT),
):
    if not x_tenant:
        raise HTTPException(400, "Header X-Tenant fehlt")
    if not COLLECTION_RE.fullmatch(collection):
        raise HTTPException(404, "Sammlung nicht gefunden")
    raw = await _read_limited(request)
    try:
        payload = json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(400, "Kein gültiges JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(400, "Erwartet ein JSON-Objekt")
    store = get_store()
    store.prune()
    record, created = store.create(x_tenant, collection, json.dumps(payload, ensure_ascii=False), idempotency_key)
    return JSONResponse(record, status_code=201 if created else 200)


@app.get("/collections/{collection}/records/{record_id}", dependencies=Protected)
def get_record(collection: str, record_id: int, tenant: str = Query(pattern=TENANT)) -> dict:
    record = get_store().get(tenant, collection, record_id)
    if record is None:
        raise HTTPException(404, "Datensatz nicht gefunden")
    return record


@app.patch("/collections/{collection}/records/{record_id}", dependencies=Protected)
def update_record(collection: str, record_id: int, body: RecordUpdate, tenant: str = Query(pattern=TENANT)) -> dict:
    if body.status and body.status not in STATUSES:
        raise HTTPException(422, f"Status muss einer von {STATUSES} sein")
    try:
        return get_store().update(tenant, collection, record_id, body.status, body.note)
    except KeyError as exc:
        raise HTTPException(404, "Datensatz nicht gefunden") from exc


@app.delete("/records", dependencies=Protected)
def clear_records(tenant: str = Query(pattern=TENANT)) -> dict:
    return {"deleted": get_store().clear(tenant)}
