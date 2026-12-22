"""Bestätigte E-Mail-Adresse und Sitzungsepoche je Benutzer

- users.email_verified: email_verified aus dem ID-Token der letzten Anmeldung (Einladungen nur damit)
- users.session_epoch: steht in jedem Sitzungs-Token; Abmelden, Rollenwechsel und Entfernen erhöhen
  sie, damit ältere Sitzungs-Cookies ungültig werden

Revision ID: 9b1e4c7d2a10
Revises: 682c6614fb7d
Create Date: 2026-12-22 12:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "9b1e4c7d2a10"
down_revision: Union[str, Sequence[str], None] = "682c6614fb7d"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("email_verified", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("session_epoch", sa.Integer(), nullable=False, server_default="0"))


def downgrade() -> None:
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("session_epoch")
        batch_op.drop_column("email_verified")
