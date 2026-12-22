from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from sqlalchemy import JSON, Column, Text, UniqueConstraint
from sqlmodel import Field, SQLModel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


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
    created_at: datetime = Field(default_factory=utcnow)


class User(SQLModel, table=True):
    __tablename__ = "users"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: Optional[int] = Field(default=None, foreign_key="tenants.id", index=True)
    email: str = Field(index=True, unique=True)
    name: str = ""
    password_hash: str
    role: Role = Role.REVIEWER
    active: bool = True
    created_at: datetime = Field(default_factory=utcnow)
    last_login_at: Optional[datetime] = None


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
    __tablename__ = "mailboxes"

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    name: str
    imap_host: str
    imap_port: int = 993
    username: str
    password_encrypted: Optional[str] = Field(default=None, sa_column=Column(Text))
    folder: str = "INBOX"
    use_case_id: int = Field(foreign_key="use_cases.id")
    model_id: Optional[str] = None
    active: bool = True
    poll_interval_seconds: int = 60
    last_polled_at: Optional[datetime] = None
    last_error: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)


class Job(SQLModel, table=True):
    __tablename__ = "jobs"
    __table_args__ = (UniqueConstraint("mailbox_id", "message_id", name="uq_job_mailbox_message"),)

    id: Optional[int] = Field(default=None, primary_key=True)
    tenant_id: int = Field(foreign_key="tenants.id", index=True)
    use_case_id: int = Field(foreign_key="use_cases.id", index=True)
    use_case_version: int
    mailbox_id: Optional[int] = Field(default=None, foreign_key="mailboxes.id")
    source: str = "api"  # api | mail | admin
    message_id: Optional[str] = None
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
    "Job",
    "JobStatus",
    "Mailbox",
    "Role",
    "Tenant",
    "UseCase",
    "UseCaseVersion",
    "User",
    "utcnow",
]
