"""Sperrlisten aktualisieren: python -m backend.app.security.feeds update [--dir PFAD]

Zeigt mit "status" den Stand je Art. Läuft täglich per Timer oder Compose-Job (docs/sicherheit.md).
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from . import status, update


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s feeds: %(message)s")
    parser = argparse.ArgumentParser(prog="python -m backend.app.security.feeds")
    parser.add_argument("command", choices=["update", "status"])
    parser.add_argument("--dir", type=Path, default=None, help="Ablage (Standard: LLM_PIPELINE_SPAM_FEEDS_DIR)")
    args = parser.parse_args()
    if args.command == "update":
        manifest = update(args.dir)
        print(json.dumps(manifest.get("kinds", {}), indent=2))
    else:
        print(json.dumps(status(args.dir), indent=2))


if __name__ == "__main__":
    main()
