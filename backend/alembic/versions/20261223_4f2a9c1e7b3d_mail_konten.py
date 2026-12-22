"""Mail-Konten: IMAP oder POP3, TLS, Zugriffsmodus, SMTP je Postfach, Cursor, Grenzen

- mailboxes.imap_host/imap_port heißen host/port (auch POP3)
- protocol, tls_mode, access_mode (Standard read_only), Ordner für Entwürfe und Gesendetes
- SMTP je Postfach (Benutzer und Passwort optional, sonst wie beim Eingang), Absender
- initial_sync_days, max_messages_per_poll, max_message_bytes, sync_cursor
- jobs.attachments: nur Angaben zu Anhängen (Name, Typ, Größe)

Bestehende Postfächer werden zu IMAP über TLS (wie bisher) im Modus read_only.

Revision ID: 4f2a9c1e7b3d
Revises: 9b1e4c7d2a10
Create Date: 2026-12-23 10:00:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel  # noqa: F401
from alembic import op

revision: str = "4f2a9c1e7b3d"
down_revision: Union[str, Sequence[str], None] = "9b1e4c7d2a10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

_STR = sqlmodel.sql.sqltypes.AutoString


def upgrade() -> None:
    with op.batch_alter_table("mailboxes", schema=None) as batch_op:
        batch_op.alter_column("imap_host", new_column_name="host", existing_type=sa.String(), existing_nullable=False)
        batch_op.alter_column("imap_port", new_column_name="port", existing_type=sa.Integer(), existing_nullable=False)
        batch_op.add_column(sa.Column("protocol", _STR(), nullable=False, server_default="imap"))
        batch_op.add_column(sa.Column("tls_mode", _STR(), nullable=False, server_default="ssl"))
        batch_op.add_column(sa.Column("access_mode", _STR(), nullable=False, server_default="read_only"))
        batch_op.add_column(sa.Column("drafts_folder", _STR(), nullable=True))
        batch_op.add_column(sa.Column("sent_folder", _STR(), nullable=True))
        batch_op.add_column(sa.Column("smtp_host", _STR(), nullable=True))
        batch_op.add_column(sa.Column("smtp_port", sa.Integer(), nullable=False, server_default="465"))
        batch_op.add_column(sa.Column("smtp_tls_mode", _STR(), nullable=False, server_default="ssl"))
        batch_op.add_column(sa.Column("smtp_username", _STR(), nullable=True))
        batch_op.add_column(sa.Column("smtp_password_encrypted", sa.Text(), nullable=True))
        batch_op.add_column(sa.Column("from_email", _STR(), nullable=True))
        batch_op.add_column(sa.Column("from_name", _STR(), nullable=True))
        batch_op.add_column(sa.Column("initial_sync_days", sa.Integer(), nullable=False, server_default="7"))
        batch_op.add_column(sa.Column("max_messages_per_poll", sa.Integer(), nullable=False, server_default="50"))
        batch_op.add_column(sa.Column("max_message_bytes", sa.Integer(), nullable=False, server_default="10000000"))
        batch_op.add_column(sa.Column("sync_cursor", sa.JSON(), nullable=True))
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.add_column(sa.Column("attachments", sa.JSON(), nullable=True))


def downgrade() -> None:
    # Ältere Versionen kennen nur IMAP: POP3-Postfächer nicht weiter abrufen
    op.execute(sa.text("UPDATE mailboxes SET active = :off WHERE protocol <> 'imap'").bindparams(off=False))
    with op.batch_alter_table("jobs", schema=None) as batch_op:
        batch_op.drop_column("attachments")
    with op.batch_alter_table("mailboxes", schema=None) as batch_op:
        for column in ("sync_cursor", "max_message_bytes", "max_messages_per_poll", "initial_sync_days", "from_name",
                       "from_email", "smtp_password_encrypted", "smtp_username", "smtp_tls_mode", "smtp_port",
                       "smtp_host", "sent_folder", "drafts_folder", "access_mode", "tls_mode", "protocol"):
            batch_op.drop_column(column)
        batch_op.alter_column("port", new_column_name="imap_port", existing_type=sa.Integer(), existing_nullable=False)
        batch_op.alter_column("host", new_column_name="imap_host", existing_type=sa.String(), existing_nullable=False)
