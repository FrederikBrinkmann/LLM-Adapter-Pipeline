from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from sqlalchemy import JSON, Column, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def as_utc(value: datetime) -> datetime:
    """Zeitpunkt mit Zeitzone. SQLite liefert Zeiten ohne Zeitzone zurück; gespeichert wird immer UTC."""
    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


class Role(str, Enum):
    SUPERADMIN = "superadmin"
    ADMIN = "admin"
    REVIEWER = "reviewer"


class JobStatus(str, Enum):
    QUEUED = "queued"
    PROCESSING = "processing"
    NEEDS_REVIEW = "needs_review"
    READY = "ready"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    REJECTED = "rejected"
    FAILED = "failed"
    # Spam/Unerwünscht: vor dem Sprachmodell aussortiert; "Kein Spam" setzt auf queued zurück
    SPAM = "spam"


class DeliveryStatus(str, Enum):
    PENDING = "pending"
    DELIVERING = "delivering"
    DELIVERED = "delivered"
    FAILED = "failed"


class ConnectorType(str, Enum):
    REST = "rest"
    WEBHOOK = "webhook"
    DEMO = "demo"


class Tenant(SQLModel, table=True):
    __tablename__ = "tenants"

    id: Optional[int] = Field(default=None, primary_key=True)
    name: str
    slug: str = Field(index=True, unique=True)
    active: bool = True
    settings: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    # Selbstbedienungs-Sandbox eines Kunden (Superadmin-Mandanten sind keine Sandbox)
    is_sandbox: bool = Field(default=False, index=True)
    owner_user_id: Optional[int] = Field(default=None, foreign_key="users.id", index=True)
    # Unter diesem Namen legt das Demo-Zielsystem die Datensätze des Mandanten ab
    demo_namespace: Optional[str] = Field(default=None, unique=True)
    created_at: datetime = Field(default_factory=utcnow)


class User(SQLModel, table=True):
    __tablename__ = "users"
    __table_args__ = (UniqueConstraint("issuer", "subject", name="uq_user_issuer_subject"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    # Anmeldung über Keycloak: (issuer, sub) ist der Schlüssel, die E-Mail nur eine Angabe
    issuer: Optional[str] = None
    subject: Optional[str] = None
    email: str = Field(index=True)
    # email_verified aus dem ID-Token der letzten Anmeldung; Einladungen nimmt nur an, wer bestätigt ist
    email_verified: bool = False
    name: str = ""
    # Nur im Passwort-Modus (lokale Entwicklung); Keycloak-Benutzer haben kein Passwort
    password_hash: Optional[str] = None
    is_superadmin: bool = False
    active: bool = True
    terms_version: Optional[str] = None
    terms_accepted_at: Optional[datetime] = None
    # Steht in jedem Sitzungs-Token; erhöhen macht alle bisherigen Sitzungen ungültig
    session_epoch: int = 0
    created_at: datetime = Field(default_factory=utcnow)
    last_login_at: Optional[datetime] = None


class Membership(SQLModel, table=True):
    """Ein Benutzer kann mehreren Mandanten angehören, mit einer Rolle je Mandant."""

    __tablename__ = "memberships"
    __table_args__ = (UniqueConstraint("tenant_id", "user_id", name="uq_membership_tenant_user"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    user_id: int = Field(foreign_key="users.id", index=True)
    role: Role = Role.REVIEWER  # admin oder reviewer
    created_at: datetime = Field(default_factory=utcnow)


class Invite(SQLModel, table=True):
    """Einladung in einen Mandanten. Gespeichert wird nur der Hash des Tokens."""

    __tablename__ = "invites"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    email: str
    role: Role = Role.REVIEWER
    token_hash: str = Field(unique=True)
    created_by: Optional[int] = Field(default=None, foreign_key="users.id")
    created_at: datetime = Field(default_factory=utcnow)
    expires_at: datetime = Field(index=True)
    accepted_at: Optional[datetime] = None
    accepted_by: Optional[int] = Field(default=None, foreign_key="users.id")
    revoked_at: Optional[datetime] = None


class ApiKey(SQLModel, table=True):
    __tablename__ = "api_keys"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    name: str
    prefix: str = Field(index=True)
    key_hash: str = Field(unique=True)
    created_by: Optional[int] = Field(default=None, foreign_key="users.id")
    created_at: datetime = Field(default_factory=utcnow)
    last_used_at: Optional[datetime] = None
    revoked_at: Optional[datetime] = None


class UseCase(SQLModel, table=True):
    __tablename__ = "use_cases"
    __table_args__ = (UniqueConstraint("tenant_id", "slug", name="uq_use_case_tenant_slug"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    name: str
    slug: str
    description: str = ""
    active: bool = True
    current_version: int = 1
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class UseCaseVersion(SQLModel, table=True):
    __tablename__ = "use_case_versions"
    __table_args__ = (UniqueConstraint("use_case_id", "version", name="uq_use_case_version"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    use_case_id: int = Field(foreign_key="use_cases.id", index=True)
    version: int
    config: dict[str, Any] = Field(sa_column=Column(JSON, nullable=False))
    note: str = ""
    created_by: Optional[int] = Field(default=None, foreign_key="users.id")
    created_at: datetime = Field(default_factory=utcnow)


class Connector(SQLModel, table=True):
    __tablename__ = "connectors"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    name: str
    type: ConnectorType
    config: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    secrets_encrypted: Optional[str] = Field(default=None, sa_column=Column(Text))
    active: bool = True
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)


class Mailbox(SQLModel, table=True):
    """Ein Mail-Konto. Eingang per IMAP oder POP3, Antworten optional per SMTP.

    access_mode: read_only (nichts im Postfach ändern), drafts (zusätzlich Antwortentwürfe per
    IMAP APPEND ablegen), send_with_approval (zusätzlich nach Freigabe durch einen Menschen per
    SMTP senden, Kopie in den Gesendet-Ordner). Automatisch gesendet wird nie.
    """

    __tablename__ = "mailboxes"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    name: str
    protocol: str = "imap"  # imap | pop3
    host: str
    port: int = 993
    tls_mode: str = "ssl"  # ssl | starttls (Klartext gibt es nicht)
    username: str
    password_encrypted: Optional[str] = Field(default=None, sa_column=Column(Text))
    folder: str = "INBOX"
    access_mode: str = "read_only"  # read_only | drafts | send_with_approval
    # Rückfallnamen, falls der Server keine SPECIAL-USE-Ordner (\Drafts, \Sent) meldet
    drafts_folder: Optional[str] = None
    sent_folder: Optional[str] = None
    smtp_host: Optional[str] = None
    smtp_port: int = 465
    smtp_tls_mode: str = "ssl"
    # Mindestversion für eigene Verbindungen: "1.2" (Standard) oder "1.3" (nur TLS 1.3)
    tls_min_version: str = "1.2"
    # Zuletzt ausgehandelt, je Verbindung: {"inbound": {"version", "cipher", "at"}, "smtp": {...}}
    tls_info: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    # Kennungen (authserv-id) des eigenen Mailservers, dessen Authentication-Results zählen; leer = keiner
    trusted_authserv_ids: Optional[list[str]] = Field(default=None, sa_column=Column(JSON))
    smtp_username: Optional[str] = None  # leer = wie beim Eingang
    smtp_password_encrypted: Optional[str] = Field(default=None, sa_column=Column(Text))  # leer = wie beim Eingang
    from_email: Optional[str] = None
    from_name: Optional[str] = None
    # Grenzen beim Import: Zeitfenster beim ersten Abruf, Anzahl je Abruf, Größe je Nachricht
    initial_sync_days: int = 7
    max_messages_per_poll: int = 50
    max_message_bytes: int = 10_000_000
    # Stand des Abrufs, Form je Protokoll (IMAP: uidvalidity, last_uid; POP3: seen)
    sync_cursor: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    use_case_id: int = Field(foreign_key="use_cases.id")
    model_id: Optional[str] = None
    active: bool = True
    poll_interval_seconds: int = 60
    last_polled_at: Optional[datetime] = None
    last_error: Optional[str] = None
    # Fehlgeschlagene Anmeldungen beim Abruf in Folge; ab LLM_PIPELINE_MAIL_AUTH_FAILURES_BEFORE_PAUSE pausiert
    # das Postfach, bis jemand das Passwort neu eingibt
    auth_failures: int = 0
    created_at: datetime = Field(default_factory=utcnow)


class MailConnectionAttempt(SQLModel, table=True):
    """Verbindungstests und fehlgeschlagene Anmeldungen, für Grenzen je Mandant und je Zielserver.

    Verhindert, dass dieser Dienst zum Durchprobieren fremder Zugangsdaten dient. Kein Benutzername,
    kein Passwort, nur Server und Ergebnis. Einträge werden nach zwei Tagen gelöscht (Aufbewahrung).
    """

    __tablename__ = "mail_connection_attempts"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(index=True)
    host: str = Field(index=True)
    kind: str = "test"  # test | poll
    auth_failed: bool = False
    created_at: datetime = Field(default_factory=utcnow, index=True)


class Job(SQLModel, table=True):
    __tablename__ = "jobs"
    __table_args__ = (
        UniqueConstraint("mailbox_id", "message_id", name="uq_job_mailbox_message"),
        UniqueConstraint("tenant_id", "ingest_key", name="uq_job_tenant_ingest_key"),
    )

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    use_case_id: int = Field(foreign_key="use_cases.id", index=True)
    use_case_version: int
    mailbox_id: Optional[int] = Field(default=None, foreign_key="mailboxes.id")
    source: str = "api"  # api | mail | admin
    message_id: Optional[str] = None
    # Idempotenz beim Einliefern per API: Hash aus Idempotency-Key oder Message-ID (je Mandant eindeutig)
    ingest_key: Optional[str] = None
    # SHA-256 des kanonischen Bodys beim Einliefern mit Idempotency-Key: gleicher Schlüssel, anderer Inhalt = 409
    ingest_body_sha256: Optional[str] = None
    in_reply_to: Optional[str] = None
    sender_email: Optional[str] = None
    sender_name: Optional[str] = None
    subject: Optional[str] = None
    input_text: str = Field(sa_column=Column(Text, nullable=False))
    model_id: str

    status: JobStatus = Field(default=JobStatus.QUEUED, index=True)
    category: Optional[str] = None
    classification_confidence: Optional[float] = None
    confidence: Optional[float] = None
    priority: Optional[str] = None
    result_json: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    payload_json: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    missing_fields: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    review_reasons: list[str] = Field(default_factory=list, sa_column=Column(JSON, nullable=False))
    llm_usage: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    # Anhänge nur als Angaben (Name, Typ, Größe); Inhalte werden nie gespeichert oder ans Modell gegeben
    attachments: Optional[list[dict[str, Any]]] = Field(default=None, sa_column=Column(JSON))
    # Prüfungen vor und nach dem Modell (docs/sicherheit.md): Bereinigung, Anweisungsversuche,
    # Absender-Vertrauen, Spam, Hochrisiko, Prüfung der Werte. Nur Zählwerte und Ergebnisse, keine Inhalte.
    security: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    injection_suspected: bool = Field(default=False, index=True)

    attempts: int = 0
    next_attempt_at: datetime = Field(default_factory=utcnow, index=True)
    error_message: Optional[str] = Field(default=None, sa_column=Column(Text))

    created_at: datetime = Field(default_factory=utcnow, index=True)
    started_at: Optional[datetime] = None
    completed_at: Optional[datetime] = None
    updated_at: datetime = Field(default_factory=utcnow)
    reviewed_by: Optional[int] = Field(default=None, foreign_key="users.id")
    reviewed_at: Optional[datetime] = None


class Delivery(SQLModel, table=True):
    __tablename__ = "deliveries"
    __table_args__ = (UniqueConstraint("job_id", "connector_id", name="uq_delivery_job_connector"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    job_id: int = Field(foreign_key="jobs.id", index=True)
    connector_id: int = Field(foreign_key="connectors.id")
    status: DeliveryStatus = Field(default=DeliveryStatus.PENDING, index=True)
    idempotency_key: str
    attempts: int = 0
    next_attempt_at: datetime = Field(default_factory=utcnow, index=True)
    request_payload: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    response_status: Optional[int] = None
    response_body: Optional[dict[str, Any]] = Field(default=None, sa_column=Column(JSON))
    external_reference: Optional[str] = None
    last_error: Optional[str] = Field(default=None, sa_column=Column(Text))
    created_at: datetime = Field(default_factory=utcnow)
    updated_at: datetime = Field(default_factory=utcnow)
    delivered_at: Optional[datetime] = None


class Correction(SQLModel, table=True):
    __tablename__ = "corrections"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    job_id: int = Field(foreign_key="jobs.id", index=True)
    use_case_id: int = Field(foreign_key="use_cases.id", index=True)
    category: Optional[str] = None
    field: str
    before: Optional[Any] = Field(default=None, sa_column=Column(JSON))
    after: Optional[Any] = Field(default=None, sa_column=Column(JSON))
    user_id: Optional[int] = Field(default=None, foreign_key="users.id")
    created_at: datetime = Field(default_factory=utcnow)


class AuditLog(SQLModel, table=True):
    __tablename__ = "audit_log"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: Optional[int] = Field(default=None, foreign_key="tenants.id", index=True)
    user_id: Optional[int] = Field(default=None, foreign_key="users.id")
    actor: str = ""
    action: str = Field(index=True)
    target_type: Optional[str] = None
    target_id: Optional[str] = None
    details: dict[str, Any] = Field(default_factory=dict, sa_column=Column(JSON, nullable=False))
    created_at: datetime = Field(default_factory=utcnow, index=True)


__all__ = [
    "ApiKey",
    "AuditLog",
    "Connector",
    "ConnectorType",
    "Correction",
    "Delivery",
    "DeliveryStatus",
    "Invite",
    "Job",
    "JobStatus",
    "Mailbox",
    "MailConnectionAttempt",
    "Membership",
    "Role",
    "Tenant",
    "UseCase",
    "UseCaseVersion",
    "User",
    "as_utc",
    "utcnow",
]
