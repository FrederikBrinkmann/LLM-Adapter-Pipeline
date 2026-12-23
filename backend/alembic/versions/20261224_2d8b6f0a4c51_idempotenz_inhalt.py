"""Idempotenz: Hash des Inhalts zum Idempotency-Key

- jobs.ingest_body_sha256: SHA-256 des kanonischen Bodys beim Einliefern mit Idempotency-Key.
  Derselbe Schlüssel mit anderem Inhalt ergibt 409 idempotency_conflict. Ältere Vorgänge haben keinen
  Hash und gelten weiter als gleich (Antwort mit dem bestehenden Vorgang).

Revision ID: 2d8b6f0a4c51
Revises: 7c3e5a9d1f20
Create Date: 2026-12-24 09:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel  # noqa: F401
from alembic import op

revision: str = "2d8b6f0a4c51"
down_revision: Union[str, Sequence[str], None] = "7c3e5a9d1f20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("ingest_body_sha256", sqlmodel.sql.sqltypes.AutoString(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.drop_column("ingest_body_sha256")
