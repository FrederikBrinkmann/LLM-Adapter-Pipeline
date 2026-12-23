"""Öffentliche Datensätze herunterladen und per sha256 prüfen.

    python -I evaluation/benchmark/cli.py download [--only sinabis gretel_de]

Ziel: <Datenordner>/raw/<quelle>/. Nur JSON/JSONL/CSV/Parquet, keine Ladeskripte, kein Pickle.
Eine Datei mit falscher Prüfsumme wird verworfen (die Quelle hat sich geändert -> Pin prüfen).
"""
from __future__ import annotations

import hashlib
import urllib.request
from pathlib import Path

from .registry import pins

ALLOWED_SUFFIXES = {".json", ".jsonl", ".csv", ".parquet", ".xml"}
USER_AGENT = "inbound-eval-downloader/1.0"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def fetch(url: str, target: Path, byte_range: str | None = None) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    if byte_range:
        request.add_header("Range", f"bytes={byte_range}")
    tmp = target.with_suffix(target.suffix + ".part")
    with urllib.request.urlopen(request, timeout=600) as response, tmp.open("wb") as out:  # noqa: S310 - feste URLs
        while chunk := response.read(1 << 20):
            out.write(chunk)
    tmp.replace(target)


def download(raw_dir: Path, only: list[str] | None = None, force: bool = False) -> dict[str, str]:
    status: dict[str, str] = {}
    for source, files in pins().items():
        if only and source not in only:
            continue
        for entry in files:
            target = raw_dir / source / entry["path"]
            if target.suffix not in ALLOWED_SUFFIXES:
                raise ValueError(f"Dateityp nicht erlaubt: {target.name}")
            target.parent.mkdir(parents=True, exist_ok=True)
            if target.exists() and not force and sha256_file(target) == entry["sha256"]:
                status[f"{source}/{entry['path']}"] = "vorhanden"
                continue
            fetch(entry["url"], target, entry.get("range"))
            actual = sha256_file(target)
            if actual != entry["sha256"]:
                target.unlink()
                raise ValueError(f"sha256 passt nicht für {source}/{entry['path']}: {actual}")
            status[f"{source}/{entry['path']}"] = "geladen"
    return status
