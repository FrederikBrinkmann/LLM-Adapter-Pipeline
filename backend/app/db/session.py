from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from sqlalchemy import event
from sqlalchemy.engine import Engine
from sqlmodel import Session, SQLModel, create_engine

from ..config import settings
from . import models  # noqa: F401  (Tabellen registrieren)


def _make_engine(url: str) -> Engine:
    kwargs: dict = {"echo": settings.database_echo}
    if url.startswith("sqlite"):
        path = url.removeprefix("sqlite:///")
        if path and path != ":memory:":
            Path(path).parent.mkdir(parents=True, exist_ok=True)
        kwargs["connect_args"] = {"check_same_thread": False}
    else:
        kwargs["pool_pre_ping"] = True
        if "+psycopg" in url:
            # Keine serverseitig vorbereiteten Abfragen: verträgt sich mit PgBouncer und mit
            # Schemaänderungen (Migrationen) bei offenen Verbindungen im Pool
            kwargs["connect_args"] = {"prepare_threshold": None}
    created = create_engine(url, **kwargs)
    if url.startswith("sqlite"):

        @event.listens_for(created, "connect")
        def _sqlite_pragmas(dbapi_connection, _record):  # pragma: no cover - trivial
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()

    return created


engine = _make_engine(settings.database_url)


def set_engine(new_engine: Engine) -> None:
    """Für Tests: andere Datenbank verwenden."""
    global engine
    engine = new_engine


def create_all() -> None:
    SQLModel.metadata.create_all(engine)


def init_db() -> None:
    """Schema anlegen, falls ausdrücklich gewünscht. Sonst übernimmt Alembic die Migrationen."""
    if settings.auto_create_schema:
        create_all()


@contextmanager
def get_session() -> Iterator[Session]:
    with Session(engine, expire_on_commit=False) as session:
        yield session


def session_dependency() -> Iterator[Session]:
    with Session(engine, expire_on_commit=False) as session:
        yield session


__all__ = ["create_all", "engine", "get_session", "init_db", "session_dependency", "set_engine"]
