"""Demo-Zielsystem: nimmt Datensätze beliebiger Form entgegen (Tickets, Leads, Aufträge).

Damit sieht man in der Demo, wie ein Vorgang im Ticketsystem, CRM oder ERP ankommt.
Sammlungen entstehen beim ersten Datensatz. Der Header Idempotency-Key verhindert Dubletten.
"""
from __future__ import annotations

import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel

DATA_PATH = Path(os.environ.get("DEMO_TARGET_DATA", Path(__file__).resolve().parent.parent / "data" / "demo_target.json"))
TOKEN = os.environ.get("DEMO_TARGET_TOKEN") or None
CORS = [o.strip() for o in os.environ.get("DEMO_TARGET_CORS", "http://localhost:5174,http://127.0.0.1:5174").split(",")]
STATUSES = ["neu", "in_bearbeitung", "wartet", "erledigt"]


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

    def records(self, tenant: str | None, collection: str | None = None) -> list[dict]:
        return [
            r
            for r in self.data["records"]
            if (tenant is None or r["tenant"] == tenant) and (collection is None or r["collection"] == collection)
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

    def update(self, record_id: int, status: str | None, note: str | None) -> dict:
        with self.lock:
            for record in self.data["records"]:
                if record["id"] == record_id:
                    if status:
                        record["status"] = status
                    if note:
                        record["notes"].append({"text": note, "at": _now()})
                    record["updated_at"] = _now()
                    self._save()
                    return record
        raise KeyError(record_id)

    def clear(self, tenant: str | None) -> int:
        with self.lock:
            before = len(self.data["records"])
            self.data["records"] = [r for r in self.data["records"] if tenant is not None and r["tenant"] != tenant]
            self._save()
            return before - len(self.data["records"])


store = Store(DATA_PATH)
app = FastAPI(title="Inbound Lab Demo-Zielsystem", version="2.0")
app.add_middleware(CORSMiddleware, allow_origins=CORS, allow_methods=["*"], allow_headers=["*"])


def _check_token(authorization: str | None) -> None:
    if TOKEN and authorization != f"Bearer {TOKEN}":
        raise HTTPException(401, "Token fehlt oder ist falsch")


class RecordUpdate(BaseModel):
    status: Optional[str] = None
    note: Optional[str] = None


@app.get("/health")
def health() -> dict:
    return {"status": "ok"}


@app.get("/collections")
def collections(tenant: Optional[str] = None) -> list[dict]:
    counts: dict[str, int] = {}
    for record in store.records(tenant):
        counts[record["collection"]] = counts.get(record["collection"], 0) + 1
    return [{"name": name, "count": count} for name, count in sorted(counts.items())]


@app.get("/collections/{collection}/records")
def list_records(collection: str, tenant: Optional[str] = None) -> list[dict]:
    return sorted(store.records(tenant, collection), key=lambda r: r["id"], reverse=True)


@app.post("/collections/{collection}/records", status_code=201)
async def create_record(
    collection: str,
    request: Request,
    idempotency_key: Optional[str] = Header(default=None),
    x_tenant: Optional[str] = Header(default=None),
    authorization: Optional[str] = Header(default=None),
):
    _check_token(authorization)
    try:
        payload = await request.json()
    except json.JSONDecodeError as exc:
        raise HTTPException(400, "Kein gültiges JSON") from exc
    if not isinstance(payload, dict):
        raise HTTPException(400, "Erwartet ein JSON-Objekt")
    record, created = store.create(x_tenant or "default", collection, payload, idempotency_key)
    from fastapi.responses import JSONResponse

    return JSONResponse(record, status_code=201 if created else 200)


@app.get("/collections/{collection}/records/{record_id}")
def get_record(collection: str, record_id: int) -> dict:
    for record in store.records(None, collection):
        if record["id"] == record_id:
            return record
    raise HTTPException(404, "Datensatz nicht gefunden")


@app.patch("/collections/{collection}/records/{record_id}")
def update_record(collection: str, record_id: int, body: RecordUpdate) -> dict:
    if body.status and body.status not in STATUSES:
        raise HTTPException(422, f"Status muss einer von {STATUSES} sein")
    try:
        return store.update(record_id, body.status, body.note)
    except KeyError as exc:
        raise HTTPException(404, "Datensatz nicht gefunden") from exc


@app.delete("/records")
def clear_records(tenant: Optional[str] = None, authorization: Optional[str] = Header(default=None)) -> dict:
    _check_token(authorization)
    return {"deleted": store.clear(tenant)}
