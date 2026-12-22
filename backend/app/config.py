from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import Field, computed_field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

ROOT_DIR = Path(__file__).resolve().parent.parent.parent
DATA_DIR = ROOT_DIR / "data"


def default_database_path() -> Path:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    return DATA_DIR / "pipeline.db"


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_prefix="LLM_PIPELINE_",
        case_sensitive=False,
        env_file=(".env",),
        extra="ignore",
    )

    api_title: str = "Inbound Lab API"
    api_description: str = "Mandantenfähige Pipeline: eingehende Mails klassifizieren, auslesen und zustellen."
    api_version: str = "0.2.0"
    environment: str = Field(default="development", description="development | production | test")

    # Sicherheit
    secret_key: str = Field(default="dev-insecure-secret-change-me", description="Schlüssel für JWT-Signaturen")
    encryption_key: str | None = Field(
        default=None,
        description="Fernet-Schlüssel für gespeicherte Zugangsdaten (Konnektoren, Postfächer)",
    )
    access_token_minutes: int = 60 * 12
    backend_cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5174",
        ]
    )

    # LLM
    llm_default_model: str = "gpt-5.2"
    llm_model_ids: list[str] = Field(default_factory=lambda: ["gpt-5.2", "gpt-5-mini", "mock"])
    llm_model_overrides: dict[str, dict[str, Any]] = Field(default_factory=dict)
    openai_api_key: str | None = None
    openai_api_base: str = "https://api.openai.com/v1"
    openai_timeout_seconds: float = 120.0
    ollama_base_url: str = "http://127.0.0.1:11434"
    ollama_timeout_seconds: float = 120.0
    llm_record_dir: str | None = Field(
        default=None,
        description="Verzeichnis, in das echte LLM-Antworten als Demo-Aufzeichnung geschrieben werden",
    )
    llm_fallback_to_mock: bool = Field(
        default=False,
        description="Bei fehlendem API-Key oder LLM-Fehler auf aufgezeichnete Demo-Antworten zurückfallen",
    )

    # Datenbank
    database_path: Path = Field(default_factory=default_database_path)
    database_url_override: str | None = Field(default=None, alias="LLM_PIPELINE_DATABASE_URL")
    database_echo: bool = False
    auto_create_schema: bool = Field(
        default=False,
        description="Tabellen beim Start ohne Alembic anlegen (nur für lokale Tests)",
    )

    # Worker
    worker_poll_interval: float = 1.0
    worker_max_attempts: int = 4
    delivery_max_attempts: int = 6
    retry_base_seconds: float = 5.0

    # Demo-Zielsystem
    demo_target_base_url: str = "http://127.0.0.1:9000"
    demo_target_token: str | None = None

    # SMTP (Nachfrage-Mails)
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_from_name: str = "Kundenservice"
    smtp_use_tls: bool = True

    @field_validator("backend_cors_origins", "llm_model_ids", mode="before")
    @classmethod
    def _parse_list(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    @computed_field
    @property
    def database_url(self) -> str:
        if self.database_url_override:
            return self.database_url_override
        return f"sqlite:///{self.database_path}"

    @property
    def is_production(self) -> bool:
        return self.environment == "production"


settings = Settings()
