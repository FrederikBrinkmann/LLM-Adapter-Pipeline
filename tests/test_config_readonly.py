"""Einstellungen laden ohne Schreibzugriff auf den Code-Ordner (Deploy-Tests laufen mit /src:ro)."""
from __future__ import annotations

from backend.app import config


def test_default_database_path_has_no_side_effects(monkeypatch, tmp_path):
    missing = tmp_path / "gibt-es-nicht" / "data"
    monkeypatch.setattr(config, "DATA_DIR", missing)
    assert config.default_database_path() == missing / "pipeline.db"
    assert not missing.exists()
