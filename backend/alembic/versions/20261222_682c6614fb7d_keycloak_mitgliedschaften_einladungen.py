"""Keycloak-Anmeldung, Mitgliedschaften, Einladungen, Sandboxen, Nutzungsbedingungen

- users: issuer + subject (Schlüssel für Keycloak-Benutzer), is_superadmin, Zustimmung zu den
  Nutzungsbedingungen; Passwort optional; E-Mail nicht mehr eindeutig (Kunden- und Mitarbeiter-Realm)
- memberships: ein Benutzer in mehreren Mandanten, Rolle je Mandant (übernimmt users.tenant_id/role)
- invites: Einladungen (nur der Hash des Tokens)
- tenants: Sandbox-Kennzeichen, Eigentümer, Namensraum im Demo-Zielsystem (bestehende: das Kürzel)

Revision ID: 682c6614fb7d
Revises: 039cebe45afa
Create Date: 2026-12-22 00:30:00

"""
from typing import Sequence, Union

import sqlalchemy as sa
import sqlmodel  # noqa: F401
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "682c6614fb7d"
down_revision: Union[str, Sequence[str], None] = "039cebe45afa"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

ROLES = ("SUPERADMIN", "ADMIN", "REVIEWER")


def _role_type() -> sa.types.TypeEngine:
    # Der Enum-Typ "role" existiert in Postgres schon (users.role); nicht noch einmal anlegen
    return sa.Enum(*ROLES, name="role").with_variant(
        postgresql.ENUM(*ROLES, name="role", create_type=False), "postgresql"
    )


def upgrade() -> None:
    bind = op.get_bind()

    # Mandanten ---------------------------------------------------------------------------
    with op.batch_alter_table("tenants", schema=None) as batch_op:
        batch_op.add_column(sa.Column("is_sandbox", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("owner_user_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("demo_namespace", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
        batch_op.create_index(batch_op.f("ix_tenants_is_sandbox"), ["is_sandbox"], unique=False)
        batch_op.create_index(batch_op.f("ix_tenants_owner_user_id"), ["owner_user_id"], unique=False)
        batch_op.create_unique_constraint("uq_tenants_demo_namespace", ["demo_namespace"])
        batch_op.create_foreign_key("fk_tenants_owner_user_id_users", "users", ["owner_user_id"], ["id"])
    # Bestehende Datensätze im Demo-Zielsystem liegen unter dem Kürzel
    bind.execute(sa.text("UPDATE tenants SET demo_namespace = slug"))

    # Benutzer: neue Spalten --------------------------------------------------------------
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("issuer", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
        batch_op.add_column(sa.Column("subject", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
        batch_op.add_column(sa.Column("is_superadmin", sa.Boolean(), nullable=False, server_default=sa.false()))
        batch_op.add_column(sa.Column("terms_version", sqlmodel.sql.sqltypes.AutoString(), nullable=True))
        batch_op.add_column(sa.Column("terms_accepted_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True))
        batch_op.alter_column("password_hash", existing_type=sqlmodel.sql.sqltypes.AutoString(), nullable=True)
        batch_op.create_unique_constraint("uq_user_issuer_subject", ["issuer", "subject"])

    # Mitgliedschaften und Einladungen ------------------------------------------------------
    op.create_table(
        "memberships",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("user_id", sa.Integer(), nullable=False),
        sa.Column("role", _role_type(), nullable=False),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.ForeignKeyConstraint(["user_id"], ["users.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("tenant_id", "user_id", name="uq_membership_tenant_user"),
    )
    with op.batch_alter_table("memberships", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_memberships_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_memberships_user_id"), ["user_id"], unique=False)

    op.create_table(
        "invites",
        sa.Column("id", sa.Integer(), nullable=False),
        sa.Column("tenant_id", sa.Integer(), nullable=False),
        sa.Column("email", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("role", _role_type(), nullable=False),
        sa.Column("token_hash", sqlmodel.sql.sqltypes.AutoString(), nullable=False),
        sa.Column("created_by", sa.Integer(), nullable=True),
        sa.Column("created_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("expires_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=False),
        sa.Column("accepted_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.Column("accepted_by", sa.Integer(), nullable=True),
        sa.Column("revoked_at", sqlmodel.sql.sqltypes.UTCDateTime(), nullable=True),
        sa.ForeignKeyConstraint(["accepted_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["created_by"], ["users.id"]),
        sa.ForeignKeyConstraint(["tenant_id"], ["tenants.id"]),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("token_hash"),
    )
    with op.batch_alter_table("invites", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_invites_expires_at"), ["expires_at"], unique=False)
        batch_op.create_index(batch_op.f("ix_invites_tenant_id"), ["tenant_id"], unique=False)

    # Daten übernehmen ------------------------------------------------------------------------
    bind.execute(sa.text(
        "INSERT INTO memberships (tenant_id, user_id, role, created_at) "
        "SELECT tenant_id, id, role, created_at FROM users WHERE tenant_id IS NOT NULL AND role <> 'SUPERADMIN'"
    ))
    bind.execute(sa.text("UPDATE users SET is_superadmin = :yes WHERE role = 'SUPERADMIN'"), {"yes": True})

    # Benutzer: alte Spalten entfernen, E-Mail nicht mehr eindeutig -----------------------------
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_users_tenant_id"))
        batch_op.drop_index(batch_op.f("ix_users_email"))
        batch_op.create_index(batch_op.f("ix_users_email"), ["email"], unique=False)
    if bind.dialect.name == "postgresql":
        # Der Fremdschlüssel hat in Postgres einen erzeugten Namen
        op.execute("ALTER TABLE users DROP CONSTRAINT IF EXISTS users_tenant_id_fkey")
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.drop_column("tenant_id")
        batch_op.drop_column("role")


def downgrade() -> None:
    bind = op.get_bind()
    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.add_column(sa.Column("tenant_id", sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column("role", _role_type(), nullable=True))

    bind.execute(sa.text("UPDATE users SET role = 'SUPERADMIN' WHERE is_superadmin = :yes"), {"yes": True})
    bind.execute(sa.text(
        "UPDATE users SET "
        "tenant_id = (SELECT m.tenant_id FROM memberships m WHERE m.user_id = users.id ORDER BY m.role, m.id LIMIT 1), "
        "role = COALESCE((SELECT m.role FROM memberships m WHERE m.user_id = users.id ORDER BY m.role, m.id LIMIT 1), "
        "'REVIEWER') WHERE role IS NULL"
    ))
    # Keycloak-Benutzer haben kein Passwort; ein unbrauchbarer Platzhalter sperrt die Anmeldung
    bind.execute(sa.text("UPDATE users SET password_hash = '!' WHERE password_hash IS NULL"))

    with op.batch_alter_table("users", schema=None) as batch_op:
        batch_op.alter_column("role", existing_type=_role_type(), nullable=False)
        batch_op.alter_column("password_hash", existing_type=sqlmodel.sql.sqltypes.AutoString(), nullable=False)
        batch_op.drop_constraint("uq_user_issuer_subject", type_="unique")
        batch_op.drop_index(batch_op.f("ix_users_email"))
        # Schlägt fehl, wenn es inzwischen dieselbe E-Mail in beiden Realms gibt
        batch_op.create_index(batch_op.f("ix_users_email"), ["email"], unique=True)
        batch_op.create_index(batch_op.f("ix_users_tenant_id"), ["tenant_id"], unique=False)
        batch_op.create_foreign_key("users_tenant_id_fkey", "tenants", ["tenant_id"], ["id"])
        batch_op.drop_column("terms_accepted_at")
        batch_op.drop_column("terms_version")
        batch_op.drop_column("is_superadmin")
        batch_op.drop_column("subject")
        batch_op.drop_column("issuer")

    with op.batch_alter_table("invites", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_invites_tenant_id"))
        batch_op.drop_index(batch_op.f("ix_invites_expires_at"))
    op.drop_table("invites")
    with op.batch_alter_table("memberships", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_memberships_user_id"))
        batch_op.drop_index(batch_op.f("ix_memberships_tenant_id"))
    op.drop_table("memberships")

    with op.batch_alter_table("tenants", schema=None) as batch_op:
        batch_op.drop_constraint("fk_tenants_owner_user_id_users", type_="foreignkey")
        batch_op.drop_constraint("uq_tenants_demo_namespace", type_="unique")
        batch_op.drop_index(batch_op.f("ix_tenants_owner_user_id"))
        batch_op.drop_index(batch_op.f("ix_tenants_is_sandbox"))
        batch_op.drop_column("demo_namespace")
        batch_op.drop_column("owner_user_id")
        batch_op.drop_column("is_sandbox")
