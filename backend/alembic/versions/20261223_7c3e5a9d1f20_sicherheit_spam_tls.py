"""Sicherheit: Prüfergebnisse je Vorgang, Spam-Status, TLS je Postfach

- jobs.security (JSON, Ergebnisse der Prüfungen ohne Inhalte), jobs.injection_suspected
- Status SPAM für Vorgänge, die vor dem Sprachmodell aussortiert wurden
- mailboxes.tls_min_version ("1.2" oder "1.3"), mailboxes.tls_info (zuletzt ausgehandelt)
- mailboxes.trusted_authserv_ids (vertrauenswürdige Mailserver-Kennungen für Authentication-Results)
- mailboxes.auth_failures und Tabelle mail_connection_attempts (Schutz fremder Mailserver)
- jobs.ingest_key (Idempotenz beim Einliefern per API, eindeutig je Mandant)
- Externe Sprachmodelle nur nach Freigabe je Modell durch einen Admin (services/model_access.py). Auch
  bestehende Mandanten bekommen keine Freigabe: ohne Freigabe laufen nur lokale Modelle.

Revision ID: 7c3e5a9d1f20
Revises: 4f2a9c1e7b3d
Create Date: 2026-12-23 18:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel  # noqa: F401
from alembic import op

revision: str = "7c3e5a9d1f20"
down_revision: Union[str, Sequence[str], None] = "4f2a9c1e7b3d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_STR = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    bind = op.get_bind()
    if bind.dialect.name == "postgresql":
        # Neuer Wert im Enum-Typ; ab Postgres 12 auch innerhalb der Transaktion erlaubt
        op.execute("ALTER TYPE jobstatus ADD VALUE IF NOT EXISTS 'SPAM'")
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("security", sa.JSON(), nullable=False, server_default="{}"))
        batch_op.add_column(sa.Column("injection_suspected", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.create_index(batch_op.f("ix_jobs_injection_suspected"), ["injection_suspected"], unique=False)
        batch_op.add_column(sa.Column("ingest_key", _STR(), nullable=True))
        batch_op.create_unique_constraint("uq_job_tenant_ingest_key", ["tenant_id", "ingest_key"])
    with op.batch_alter_table("mailboxes", schema=None) as batch_op:
        batch_op.add_column(sa.Column("tls_min_version", _STR(), nullable=False, server_default="1.2"))
        batch_op.add_column(sa.Column("tls_info", sa.JSON(), nullable=True))
        batch_op.add_column(sa.Column("auth_failures", sa.Integer(), nullable=False, server_default="0"))
        batch_op.add_column(sa.Column("trusted_authserv_ids", sa.JSON(), nullable=True))
    op.create_table(
        "mail_connection_attempts",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("host", _STR(), nullable=False),
        sa.Column("kind", _STR(), nullable=False),
        sa.Column("auth_failed", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    with op.batch_alter_table("mail_connection_attempts", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_mail_connection_attempts_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_mail_connection_attempts_host"), ["host"], unique=False)
        batch_op.create_index(batch_op.f("ix_mail_connection_attempts_created_at"), ["created_at"], unique=False)


def downgrade() -> None:
    # Den Enum-Wert kann Postgres nicht entfernen; Spam-Vorgänge gelten danach als abgelehnt
    op.execute(sa.text("UPDATE jobs SET status = 'REJECTED' WHERE status = 'SPAM'"))
    with op.batch_alter_table("mail_connection_attempts", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_mail_connection_attempts_created_at"))
        batch_op.drop_index(batch_op.f("ix_mail_connection_attempts_host"))
        batch_op.drop_index(batch_op.f("ix_mail_connection_attempts_tenant_id"))
    op.drop_table("mail_connection_attempts")
    with op.batch_alter_table("mailboxes", schema=None) as batch_op:
        batch_op.drop_column("trusted_authserv_ids")
        batch_op.drop_column("auth_failures")
        batch_op.drop_column("tls_info")
        batch_op.drop_column("tls_min_version")
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.drop_constraint("uq_job_tenant_ingest_key", type_="unique")
        batch_op.drop_column("ingest_key")
        batch_op.drop_index(batch_op.f("ix_jobs_injection_suspected"))
        batch_op.drop_column("injection_suspected")
        batch_op.drop_column("security")
