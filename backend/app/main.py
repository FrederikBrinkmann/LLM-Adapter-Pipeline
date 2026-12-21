from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import time
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from . import monitoring
from .config import settings
from .db import init_db
from .llm.setup import initialize_models
from .routes import ROUTERS
from .security import check_production_settings

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(name)s: %(message)s")
logger = logging.getLogger(__name__)
access_logger = logging.getLogger("inbound.access")


async def _flush_http_stats() -> None:
    while True:
        await asyncio.sleep(monitoring.HTTP_WINDOW_S)
        try:
            monitoring.http_stats.flush()
        except Exception:  # noqa: BLE001 - Monitoring darf die API nie stören
            logger.exception("Monitoring: http-Ereignis fehlgeschlagen")


@asynccontextmanager
async def lifespan(_: FastAPI):
    problems = check_production_settings()
    if problems:
        raise RuntimeError("Unsichere Konfiguration: " + "; ".join(problems))
    init_db()
    initialize_models()
    task = asyncio.create_task(_flush_http_stats()) if settings.monitoring_events_dir else None
    yield
    if task:
        task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await task


class RequestGuard:
    """Begrenzt die Größe des Anfragekörpers und protokolliert Anfragen ohne persönliche Daten.

    Protokolliert werden Methode, Pfad ohne Query-String, Status und Dauer, keine IP-Adressen.
    Pfade mit Geheimnissen gibt es nicht: Einladungs-Tokens und OIDC-Codes stehen im Körper bzw.
    im Query-String, der nicht protokolliert wird.
    """

    def __init__(self, app, max_bytes: int):
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.monotonic()
        status_holder = {"code": 500}
        headers = dict(scope.get("headers") or [])
        length = headers.get(b"content-length")
        if length is not None and (not length.isdigit() or int(length) > self.max_bytes):
            await self._too_large(send)
            self._done(scope, 413, started)
            return
        received = 0

        async def limited_receive():
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > self.max_bytes:
                    raise _TooLarge()
            return message

        async def tracking_send(message):
            if message["type"] == "http.response.start":
                status_holder["code"] = message["status"]
            await send(message)

        try:
            await self.app(scope, limited_receive, tracking_send)
        except _TooLarge:
            await self._too_large(send)
            status_holder["code"] = 413
        finally:
            self._done(scope, status_holder["code"], started)

    @staticmethod
    async def _too_large(send) -> None:
        body = json.dumps({"detail": {"code": "request_too_large", "message": "Anfrage zu groß"}}).encode()
        await send({"type": "http.response.start", "status": 413,
                    "headers": [(b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    @staticmethod
    def _done(scope, status_code: int, started: float) -> None:
        seconds = time.monotonic() - started
        path = scope.get("path", "")
        if path != "/health":
            monitoring.http_stats.record(status_code, seconds)
        access_logger.info("%s %s %s %.0fms", scope.get("method"), path[:200], status_code, seconds * 1000)


class _TooLarge(Exception):
    pass


docs = not settings.is_production
app = FastAPI(
    title=settings.api_title,
    description=settings.api_description,
    version=settings.api_version,
    lifespan=lifespan,
    docs_url="/docs" if docs else None,
    redoc_url="/redoc" if docs else None,
    openapi_url="/openapi.json" if docs else None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=list(settings.backend_cors_origins),
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
    allow_headers=["Authorization", "Content-Type", "X-API-Key", "X-Tenant", "X-Requested-With"],
)
app.add_middleware(RequestGuard, max_bytes=settings.max_request_bytes)

for router in ROUTERS:
    app.include_router(router)
