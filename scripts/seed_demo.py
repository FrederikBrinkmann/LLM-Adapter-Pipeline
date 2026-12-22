#!/usr/bin/env python3
"""Demo-Mandant mit drei Use-Cases, Demo-Konnektoren und Zugängen anlegen.

    python scripts/seed_demo.py                 # Passwörter werden erzeugt
    DEMO_ADMIN_PASSWORD=... python scripts/seed_demo.py
    python scripts/seed_demo.py --model mock    # Demo ohne Sprachmodell

Neu erzeugte Passwörter stehen danach in data/demo_credentials.txt (nicht im Git).
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.config import DATA_DIR  # noqa: E402
from backend.app.db import get_session  # noqa: E402
from backend.app.demo.seed import seed_demo  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--model", help="Standardmodell der Demo-Use-Cases, z. B. gpt-5.2 oder mock")
    args = parser.parse_args()
    with get_session() as session:
        result = seed_demo(
            session,
            superadmin_email=os.environ.get("DEMO_SUPERADMIN_EMAIL", "admin@inbound.local"),
            superadmin_password=os.environ.get("DEMO_SUPERADMIN_PASSWORD"),
            admin_email=os.environ.get("DEMO_ADMIN_EMAIL", "demo@inbound.local"),
            admin_password=os.environ.get("DEMO_ADMIN_PASSWORD"),
            model_id=args.model,
        )
    print("Angelegt:" if result.created else "Nichts Neues angelegt.", ", ".join(result.created))
    lines = []
    if result.superadmin_password:
        lines.append(f"Superadmin: {result.superadmin_email} / {result.superadmin_password}")
    if result.admin_password:
        lines.append(f"Demo-Admin: {result.admin_email} / {result.admin_password}")
    if lines:
        DATA_DIR.mkdir(parents=True, exist_ok=True)
        path = DATA_DIR / "demo_credentials.txt"
        with path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
        os.chmod(path, 0o600)
        print(f"Neue Zugangsdaten stehen in {path}")


if __name__ == "__main__":
    main()
