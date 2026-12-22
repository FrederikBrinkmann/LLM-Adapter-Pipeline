from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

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
    access_token_minutes: int = Field(default=60 * 8, description="Lebensdauer der Sitzung (Cookie und JWT)")
    backend_cors_origins: list[str] = Field(
        default_factory=lambda: [
            "http://localhost:5173",
            "http://127.0.0.1:5173",
            "http://localhost:5174",
            "http://127.0.0.1:5174",
        ]
    )

    # Öffentliche Adresse und Anmeldung
    public_base_url: str = Field(
        default="http://localhost:5173",
        description="Öffentliche Adresse der Admin-Oberfläche ohne Schrägstrich am Ende, "
        "z. B. https://raum5.tech/inbound/app. Daraus entstehen Redirect-URIs, Einladungslinks und der Cookie-Pfad.",
    )
    auth_mode: Literal["password", "oidc"] = Field(
        default="password", description="oidc: Anmeldung nur über Keycloak; password: nur für lokale Entwicklung und Tests"
    )
    cookie_secure: bool | None = Field(default=None, description="Secure-Flag der Cookies; leer = bei https automatisch an")
    session_cookie_name: str = "ilab_session"
    state_cookie_name: str = "ilab_oidc"
    oidc_state_minutes: int = 10
    oidc_http_timeout_seconds: float = 10.0
    oidc_cache_seconds: int = 3600
    oidc_kunden_issuer: str = "https://raum5.tech/auth/realms/kunden"
    oidc_kunden_client_id: str = "inbound"
    oidc_kunden_client_secret: str | None = None
    oidc_staff_issuer: str = "https://raum5.tech/auth/realms/raum5"
    oidc_staff_client_id: str = "inbound-staff"
    oidc_staff_client_secret: str | None = None
    superadmin_staff_subjects: list[str] = Field(
        default_factory=list,
        description="Keycloak-sub aus dem Mitarbeiter-Realm, die Superadmin werden. Ist die Liste gesetzt, "
        "muss der sub passen (und, falls auch Benutzernamen gesetzt sind, zusätzlich der Benutzername).",
    )
    superadmin_staff_usernames: list[str] = Field(
        default_factory=list,
        description="preferred_username aus dem Mitarbeiter-Realm; nur Rückfall ohne sub-Liste oder zusätzliche Bedingung",
    )
    terms_version: str = Field(default="2026-12-21", description="Aktuelle Fassung der Nutzungsbedingungen")
    sandbox_model_id: str = Field(default="mock", description="Standardmodell der Use-Cases einer neuen Sandbox")
    invite_days: int = 7

    # Missbrauchsgrenzen (pro Mandant; ein Superadmin kann sie je Mandant in settings.limits anheben)
    max_jobs_per_day: int = 200
    max_use_cases: int = 10
    max_connectors: int = 10
    max_api_keys: int = 5
    max_pending_invites: int = 20
    max_members: int = 10
    max_mailboxes: int = 3
    max_email_bytes: int = 100_000
    max_request_bytes: int = 1_000_000
    rate_limit_auth_per_minute: int = 30
    rate_limit_ingest_per_minute: int = 60
    rate_limit_dry_run_per_minute: int = 30
    rate_limit_render_mapping_per_minute: int = 120
    rate_limit_config_saves_per_minute: int = 20
    rate_limit_followups_per_minute: int = 5
    rate_limit_replies_per_minute: int = Field(default=5, description="Antworten senden oder als Entwurf ablegen")
    rate_limit_reply_drafts_per_minute: int = Field(default=20, description="Antwortentwürfe vom Sprachmodell")
    rate_limit_mailbox_tests_per_minute: int = 10
    # Was Postfächer im Postfach selbst tun dürfen. Ohne Freischaltung nur lesen: Entwürfe ablegen und
    # Senden erst, wenn Betrieb und Rechtstexte dafür bereit sind.
    mail_access_modes: list[Literal["read_only", "drafts", "send_with_approval"]] = Field(
        default=["read_only"],
        description="Erlaubte Zugriffsmodi für Postfächer, z. B. [\"read_only\",\"drafts\",\"send_with_approval\"]",
    )
    max_use_case_versions: int = Field(
        default=50, description="Versionen je Use-Case; ältere ohne Vorgänge werden beim Speichern gelöscht"
    )

    # Mapping-Vorlagen laufen in eigenen Prozessen mit Grenzen (siehe usecases/render_worker.py)
    mapping_timeout_seconds: float = 3.0
    mapping_memory_mb: int = 256
    mapping_workers: int = 2
    allow_private_targets: bool = Field(
        default=False,
        description="Kundensysteme, Webhooks und Mail-Server dürfen private oder lokale Adressen haben (nur Entwicklung)",
    )

    # Aufbewahrung (Tage)
    retention_job_days: int = 30
    retention_audit_days: int = 180
    retention_sandbox_inactive_days: int = 90
    retention_interval_seconds: int = 3600

    # Betriebsereignisse für das Monitoring (siehe MONITORING_EVENTS.md)
    monitoring_events_dir: str | None = None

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

    # SMTP für Nachfrage-Mails aus Vorgängen ohne sendefähiges Postfach (Rückfall); Postfächer im Modus
    # send_with_approval senden über ihren eigenen SMTP-Zugang
    smtp_host: str | None = None
    smtp_port: int = 587
    smtp_user: str | None = None
    smtp_password: str | None = None
    smtp_from_email: str | None = None
    smtp_from_name: str = "Kundenservice"
    smtp_use_tls: bool = True

    @field_validator("backend_cors_origins", "llm_model_ids", "superadmin_staff_usernames", "superadmin_staff_subjects",
                     mode="before")
    @classmethod
    def _parse_list(cls, value: Any) -> Any:
        if isinstance(value, str):
            text = value.strip()
            if text.startswith("["):
                return json.loads(text)
            return [item.strip() for item in text.split(",") if item.strip()]
        return value

    @field_validator("cookie_secure", mode="before")
    @classmethod
    def _empty_is_auto(cls, value: Any) -> Any:
        # docker compose reicht nicht gesetzte Variablen als leeren Text durch
        if isinstance(value, str) and not value.strip():
            return None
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

    @property
    def public_base(self) -> str:
        return self.public_base_url.rstrip("/")

    @property
    def public_origin(self) -> str:
        parts = urlsplit(self.public_base)
        return f"{parts.scheme}://{parts.netloc}"

    @property
    def cookie_path(self) -> str:
        """Pfad der Admin-Oberfläche aus Sicht des Browsers, z. B. /inbound/app/."""
        return urlsplit(self.public_base).path.rstrip("/") + "/"

    @property
    def secure_cookies(self) -> bool:
        if self.cookie_secure is not None:
            return self.cookie_secure
        return self.public_base.startswith("https://")


settings = Settings()
