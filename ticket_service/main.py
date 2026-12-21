"""Demo-Zielsystem: nimmt Datensätze beliebiger Form entgegen (Tickets, Leads, Aufträge).

Damit sieht man in der Demo, wie ein Vorgang im Ticketsystem, CRM oder ERP ankommt.
Sammlungen entstehen beim ersten Datensatz. Der Header Idempotency-Key verhindert Dubletten.

Der Dienst ist nur im internen Netz erreichbar. Mit DEMO_TARGET_TOKEN verlangt er das Token bei
jeder Anfrage außer /health; die öffentliche Oberfläche fragt über das Backend an, das Anmeldung
und Mandant prüft. Jede Anfrage nennt den Namensraum eines Mandanten (tenant), es gibt keine
mandantenübergreifenden Abfragen. Datensätze älter als DEMO_TARGET_RETENTION_DAYS (Standard 30)
werden gelöscht.
"""
from __future__ import annotations

import hmac
import json
import logging
import os
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

DATA_PATH = Path(os.environ.get("DEMO_TARGET_DATA", Path(__file__).resolve().parent.parent / "data" / "demo_target.json"))
TOKEN = os.environ.get("DEMO_TARGET_TOKEN") or None
RETENTION_DAYS = int(os.environ.get("DEMO_TARGET_RETENTION_DAYS", "30"))
STATUSES = ["neu", "in_bearbeitung", "wartet", "erledigt"]
TENANT = r"^[A-Za-z0-9_-]{1,64}$"
logger = logging.getLogger("demo-target")
if TOKEN is None:
    logger.warning("DEMO_TARGET_TOKEN ist nicht gesetzt: nur für lokale Entwicklung geeignet")


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class Store:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.lock = threading.Lock()
        self.data: dict[str, Any] = {"next_id": 1, "records": []}
        if path.exists():
            try:
                self.data = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                pass

    def _save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.replace(self.path)

    def prune(self) -> int:
        """Löscht Datensätze, die älter als die Aufbewahrungsfrist sind."""
        cutoff = (datetime.now(timezone.utc) - timedelta(days=RETENTION_DAYS)).isoformat()
        with self.lock:
            before = len(self.data["records"])
            self.data["records"] = [r for r in self.data["records"] if r.get("created_at", "") >= cutoff]
            removed = before - len(self.data["records"])
            if removed:
                self._save()
            return removed

    def records(self, tenant: str, collection: str | None = None) -> list[dict]:
        return [
            r
            for r in self.data["records"]
            if r["tenant"] == tenant and (collection is None or r["collection"] == collection)
        ]

    def create(self, tenant: str, collection: str, payload: dict, key: str | None) -> tuple[dict, bool]:
        with self.lock:
            if key:
                for record in self.data["records"]:
                    if record["tenant"] == tenant and record.get("idempotency_key") == key:
                        return record, False
            record = {
                "id": self.data["next_id"],
                "tenant": tenant,
                "collection": collection,
                "status": "neu",
                "idempotency_key": key,
                "data": payload,
                "notes": [],
                "created_at": _now(),
                "updated_at": _now(),
            }
            self.data["next_id"] += 1
            self.data["records"].append(record)
            self._save()
            return record, True

    def update(self, tenant: str, record_id: int, status: str | None, note: str | None) -> dict:
        with self.lock:
            for record in self.data["records"]:
                if record["id"] == record_id and record["tenant"] == tenant:
                    if status:
                        record["status"] = status
                    if note:
                        record["notes"].append({"text": note, "at": _now()})
                    record["updated_at"] = _now()
                    self._save()
                    return record
        raise KeyError(record_id)

    def clear(self, tenant: str) -> int:
        with self.lock:
            before = len(self.data["records"])
            self.data["records"] = [r for r in self.data["records"] if r["tenant"] != tenant]
            self._save()
            return before - len(self.data["records"])


store = Store(DATA_PATH)
store.prune()


def check_token(authorization: Optional[str] = Header(default=None)) -> None:
    if TOKEN and not hmac.compare_digest(authorization or "", f"Bearer {TOKEN}"):
        raise HTTPException(401, "Token fehlt oder ist falsch")


app = FastAPI(title="Inbound Lab Demo-Zielsystem", version="3.0", docs_url=None, redoc_url=None, openapi_url=None)
Protected = [Depends(check_token)]


class RecordUpdate(BaseModel):
    status: Optional[str] = None
    note: Optional[str] = Field(default=None, max_length=2000)


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/collections", dependencies=Protected)
def collections(tenant: str = Query(pattern=TENANT)) -> list[dict]:
    counts: dict[str, int] = {}
    for record in store.records(tenant):
        counts[record["collection"]] = counts.get(record["collection"], 0) + 1
    return [{"name": name, "count": count} for name, count in sorted(counts.items())]


@app.get("/collections/{collection}/records", dependencies=Protected)
def list_records(collection: str, tenant: str = Query(pattern=TENANT)) -> list[dict]:
    return sorted(store.records(tenant, collection), key=lambda r: r["id"], reverse=True)


@app.post("/collections/{collection}/records", status_code=201, dependencies=Protected)
async def create_record(
    collection: str,
    request: Request,
    idempotency_key: Optional[str] = Header(default=None),
    x_tenant: Optional[str] = Header(default=None, pattern=TENANT),
):
    if not x_tenant:
        raise HTTPException(400, "Header X-Tenant fehlt")
    try:
        payload = await request.json()
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Kein gültiges JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(400, "Erwartet ein JSON-Objekt")
    store.prune()
    record, created = store.create(x_tenant, collection, payload, idempotency_key)
    return JSONResponse(record, status_code=201 if created else 200)


@app.get("/collections/{collection}/records/{record_id}", dependencies=Protected)
def get_record(collection: str, record_id: int, tenant: str = Query(pattern=TENANT)) -> dict:
    for record in store.records(tenant, collection):
        if record["id"] == record_id:
            return record
    raise HTTPException(404, "Datensatz nicht gefunden")


@app.patch("/collections/{collection}/records/{record_id}", dependencies=Protected)
def update_record(collection: str, record_id: int, body: RecordUpdate, tenant: str = Query(pattern=TENANT)) -> dict:
    if body.status and body.status not in STATUSES:
        raise HTTPException(422, f"Status muss einer von {STATUSES} sein")
    try:
        return store.update(tenant, record_id, body.status, body.note)
    except KeyError as exc:
        raise HTTPException(404, "Datensatz nicht gefunden") from exc


@app.delete("/records", dependencies=Protected)
def clear_records(tenant: str = Query(pattern=TENANT)) -> dict:
    return {"deleted": store.clear(tenant)}
