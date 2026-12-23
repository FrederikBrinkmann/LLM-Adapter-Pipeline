"""Sperrlisten (Domains) für den Spamfilter: herunterladen, prüfen, lokal nachschlagen.

Abgleich nur lokal: keine Abfrage je Mail bei Dritten. Je Art (phishing, malware, adult,
disposable) liegt eine sortierte Textdatei (eine Domain je Zeile) im Ordner
LLM_PIPELINE_SPAM_FEEDS_DIR (Standard data/feeds), dazu manifest.json mit Stand und Anzahl.
Nachgeschlagen wird per Binärsuche direkt in der Datei (mmap): wenig Speicher auch bei
Millionen Einträgen.

Aktualisieren: python -m backend.app.security.feeds update (täglich per Timer, siehe
docs/sicherheit.md). Schlägt eine Quelle fehl, bleibt der letzte gute Stand dieser Art stehen.
Ohne Listen arbeitet der Filter weiter, nur ohne diesen Teil.
"""
from __future__ import annotations

import io
import json
import logging
import mmap
import os
import re
import tarfile
import tempfile
import threading
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

from ...config import settings
from .sources import FEEDS, KINDS, Feed, enabled_feeds

logger = logging.getLogger(__name__)

MANIFEST = "manifest.json"
_DOMAIN = re.compile(r"^(?=.{4,253}$)(?:[a-z0-9_](?:[a-z0-9_-]{0,61}[a-z0-9])?\.)+(?:[a-z]{2,63}|xn--[a-z0-9-]{1,59})$")
MIN_ENTRIES = 5  # weniger gilt als kaputter Download


class SortedDomains:
    """Sortierte Domainliste in einer Datei; Suche per Binärsuche über mmap."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._file = open(path, "rb")
        size = os.fstat(self._file.fileno()).st_size
        self._map = mmap.mmap(self._file.fileno(), 0, access=mmap.ACCESS_READ) if size else None

    def __contains__(self, domain: str) -> bool:
        data = self._map
        if data is None:
            return False
        needle = domain.encode("ascii", "ignore")
        lo, hi = 0, len(data)  # lo und hi liegen immer auf Zeilenanfängen
        while lo < hi:
            mid = (lo + hi) // 2
            start = data.rfind(b"\n", 0, mid) + 1
            end = data.find(b"\n", start)
            end = len(data) if end == -1 else end
            line = data[start:end]
            if line == needle:
                return True
            if line < needle:
                lo = end + 1
            else:
                hi = start
        return False

    def close(self) -> None:
        if self._map is not None:
            self._map.close()
        self._file.close()


@dataclass
class Hit:
    kind: str
    domain: str


class FeedStore:
    def __init__(self, directory: Path) -> None:
        self.directory = directory
        self.lists: dict[str, SortedDomains] = {}
        self.manifest: dict = {}
        manifest = directory / MANIFEST
        if manifest.exists():
            try:
                self.manifest = json.loads(manifest.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                self.manifest = {}
        for kind in KINDS:
            path = directory / f"{kind}.txt"
            if path.exists():
                try:
                    self.lists[kind] = SortedDomains(path)
                except OSError:
                    logger.warning("Sperrliste %s nicht lesbar", kind)

    def lookup(self, domain: str | None, kinds: tuple[str, ...] = KINDS) -> list[Hit]:
        """Treffer für die Domain oder eine übergeordnete Domain (ohne die Endung allein)."""
        if not domain:
            return []
        labels = domain.lower().strip(".").split(".")
        candidates = [".".join(labels[i:]) for i in range(len(labels) - 1)]
        hits = []
        for kind in kinds:
            entries = self.lists.get(kind)
            if entries is None:
                continue
            for candidate in candidates:
                if candidate in entries:
                    hits.append(Hit(kind, candidate))
                    break
        return hits

    @property
    def available(self) -> list[str]:
        return sorted(self.lists)


_store: FeedStore | None = None
_lock = threading.Lock()


def get_store() -> FeedStore:
    global _store
    with _lock:
        if _store is None:
            _store = FeedStore(settings.feeds_dir)
        return _store


def reload_store(directory: Path | None = None) -> FeedStore:
    global _store
    with _lock:
        _store = FeedStore(directory or settings.feeds_dir)
        return _store


# Aktualisieren --------------------------------------------------------------------------------
def parse(feed: Feed, payload: bytes) -> set[str]:
    if feed.format.startswith("tar:"):
        member = feed.format[4:]
        with tarfile.open(fileobj=io.BytesIO(payload), mode="r:*") as archive:
            info = archive.getmember(member)
            if not info.isfile() or info.size > feed.max_bytes:
                raise ValueError("Eintrag im Archiv fehlt oder ist zu groß")
            handle = archive.extractfile(info)
            payload = handle.read() if handle else b""
    domains: set[str] = set()
    for raw_line in payload.decode("utf-8", "replace").splitlines():
        line = raw_line.split("#", 1)[0].strip().lower()
        if not line:
            continue
        if feed.format == "hosts":
            parts = line.split()
            if len(parts) < 2 or parts[0] not in ("0.0.0.0", "127.0.0.1"):
                continue
            line = parts[1]
        line = line.lstrip("*.").rstrip(".")
        if line.startswith("www."):
            line = line[4:]
        if _DOMAIN.match(line):
            domains.add(line)
    return domains


def _download(feed: Feed) -> bytes:
    import httpx

    if not feed.url.startswith("https://"):
        raise ValueError("nur HTTPS")
    with httpx.Client(timeout=60.0, follow_redirects=False) as client:
        with client.stream("GET", feed.url) as response:
            response.raise_for_status()
            chunks, total = [], 0
            for chunk in response.iter_bytes():
                total += len(chunk)
                if total > feed.max_bytes:
                    raise ValueError("Datei größer als erlaubt")
                chunks.append(chunk)
    return b"".join(chunks)


def _write_sorted(path: Path, domains: set[str]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.stem}-")
    with os.fdopen(fd, "wb") as handle:
        handle.write(b"\n".join(sorted(d.encode("ascii") for d in domains)))
    os.replace(tmp, path)


def update(directory: Path | None = None, feeds: list[Feed] | None = None,
           fetch: Callable[[Feed], bytes] = _download) -> dict:
    """Lädt alle aktiven Quellen, schreibt je Art eine Liste. Liefert das neue Manifest."""
    from ... import monitoring

    directory = directory or settings.feeds_dir
    directory.mkdir(parents=True, exist_ok=True)
    try:
        manifest = json.loads((directory / MANIFEST).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {"feeds": {}, "kinds": {}}
    by_kind: dict[str, set[str]] = {}
    failed_kinds: set[str] = set()
    now = datetime.now(timezone.utc).isoformat(timespec="seconds")
    for feed in feeds if feeds is not None else enabled_feeds():
        try:
            domains = parse(feed, fetch(feed))
            if len(domains) < MIN_ENTRIES:
                raise ValueError("zu wenige Einträge")
        except Exception as exc:  # noqa: BLE001 - eine kaputte Quelle darf die anderen nicht stoppen
            logger.warning("Sperrliste %s nicht aktualisiert (%s)", feed.name, exc.__class__.__name__)
            failed_kinds.add(feed.kind)
            manifest.setdefault("feeds", {}).setdefault(feed.name, {})["last_error_at"] = now
            monitoring.emit("worker", "feed_update", feed=feed.kind, outcome="failed", entries=0)
            continue
        by_kind.setdefault(feed.kind, set()).update(domains)
        manifest.setdefault("feeds", {})[feed.name] = {"kind": feed.kind, "entries": len(domains), "updated_at": now,
                                                      "license": feed.license}
    for kind, domains in by_kind.items():
        if kind in failed_kinds and (directory / f"{kind}.txt").exists():
            continue  # unvollständig: letzten guten Stand behalten
        _write_sorted(directory / f"{kind}.txt", domains)
        manifest.setdefault("kinds", {})[kind] = {"entries": len(domains), "updated_at": now}
        monitoring.emit("worker", "feed_update", feed=kind, outcome="ok", entries=len(domains))
    manifest["version"] = now
    tmp = directory / f".{MANIFEST}.tmp"
    tmp.write_text(json.dumps(manifest, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, directory / MANIFEST)
    return manifest


def status(directory: Path | None = None) -> dict:
    """Stand je Art (Anzahl, Alter in Stunden) für Oberfläche und Monitoring."""
    store = get_store() if directory is None else FeedStore(directory)
    kinds = (store.manifest or {}).get("kinds", {})
    out = {}
    for kind in KINDS:
        info = kinds.get(kind)
        if not info or kind not in store.lists:
            out[kind] = {"entries": 0, "age_hours": None}
            continue
        try:
            age = datetime.now(timezone.utc) - datetime.fromisoformat(info["updated_at"])
            hours = int(age.total_seconds() // 3600)
        except (KeyError, ValueError):
            hours = None
        out[kind] = {"entries": int(info.get("entries", 0)), "age_hours": hours}
    return out


__all__ = ["FEEDS", "KINDS", "Feed", "FeedStore", "Hit", "SortedDomains", "get_store", "parse", "reload_store",
           "status", "update"]
