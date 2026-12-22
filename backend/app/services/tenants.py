"""Mandanten, Sandboxen, Mitgliedschaften und das Löschen von Mandanten und Benutzern."""
from __future__ import annotations

import logging
import secrets

import httpx
from sqlalchemy import delete, func, update
from sqlmodel import Session, select

from ..config import settings
from ..db import (
    ApiKey,
    AuditLog,
    Connector,
    Correction,
    Delivery,
    Invite,
    Job,
    Mailbox,
    Membership,
    Role,
    Tenant,
    UseCase,
    UseCaseVersion,
    User,
)

logger = logging.getLogger(__name__)


def new_namespace() -> str:
    # Mit Unterstrich: kann nie mit einem Mandanten-Kürzel übereinstimmen
    return "ns_" + secrets.token_hex(12)


def demo_namespace(session: Session, tenant: Tenant) -> str:
    """Namensraum des Mandanten im Demo-Zielsystem; wird beim ersten Bedarf vergeben."""
    if not tenant.demo_namespace:
        tenant.demo_namespace = new_namespace()
        session.add(tenant)
        session.commit()
    return tenant.demo_namespace


# Mitgliedschaften ------------------------------------------------------------------------
def member_count(session: Session, tenant_id: int) -> int:
    return session.exec(select(func.count()).select_from(Membership).where(Membership.tenant_id == tenant_id)).one()


def admin_count(session: Session, tenant_id: int) -> int:
    return session.exec(
        select(func.count()).select_from(Membership).where(Membership.tenant_id == tenant_id,
                                                           Membership.role == Role.ADMIN)
    ).one()


def tenant_lock_statement(tenant_id: int):
    return select(Tenant).where(Tenant.id == tenant_id).with_for_update()


def lock_tenant(session: Session, tenant_id: int) -> Tenant | None:
    """Sperrt den Mandanten bis zum Commit, damit Prüfen und Ändern der Mitglieder nicht überholt werden.

    Postgres: SELECT … FOR UPDATE, gleichzeitige Änderungen warten. SQLite (Tests, Entwicklung) kennt
    keine Zeilensperren; dort serialisiert die Datenbank Schreibzugriffe ohnehin.
    """
    return session.exec(tenant_lock_statement(tenant_id)).one_or_none()


def get_membership(session: Session, tenant_id: int, user_id: int) -> Membership | None:
    return session.exec(
        select(Membership).where(Membership.tenant_id == tenant_id, Membership.user_id == user_id)
    ).first()


def revoke_sessions(session: Session, user_id: int | None) -> None:
    """Macht alle bisherigen Sitzungen des Benutzers ungültig (ohne Commit)."""
    if user_id is not None:
        session.exec(update(User).where(User.id == user_id).values(session_epoch=User.session_epoch + 1))  # type: ignore[call-overload]


# Sandbox ---------------------------------------------------------------------------------
def owned_sandbox(session: Session, user: User) -> Tenant | None:
    return session.exec(select(Tenant).where(Tenant.owner_user_id == user.id, Tenant.is_sandbox == True)).first()  # noqa: E712


def _free_slug(session: Session) -> str:
    while True:
        slug = "sandbox-" + secrets.token_hex(4)
        if session.exec(select(Tenant).where(Tenant.slug == slug)).first() is None:
            return slug


def create_sandbox(session: Session, user: User) -> Tenant:
    """Eigene Sandbox mit den drei Demo-Use-Cases; der Benutzer ist ihr Admin."""
    from ..demo.seed import seed_tenant_content

    display = (user.name or "").strip()
    name = f"Sandbox von {display}"[:80] if display else "Meine Sandbox"
    tenant = Tenant(
        name=name,
        slug=_free_slug(session),
        is_sandbox=True,
        owner_user_id=user.id,
        demo_namespace=new_namespace(),
        settings={"sender_name": "Inbound Lab Sandbox", "signature": "Ihr Team"},
    )
    session.add(tenant)
    session.commit()
    session.refresh(tenant)
    session.add(Membership(tenant_id=tenant.id, user_id=user.id, role=Role.ADMIN))
    session.commit()
    seed_tenant_content(session, tenant, settings.sandbox_model_id)
    return tenant


def is_customer(user: User) -> bool:
    return bool(user.issuer) and user.issuer == settings.oidc_kunden_issuer and not user.is_superadmin


def ensure_sandbox(session: Session, user: User) -> Tenant | None:
    """Kunden bekommen nach Zustimmung zu den Nutzungsbedingungen genau eine Sandbox."""
    if not is_customer(user) or user.terms_version != settings.terms_version:
        return None
    return owned_sandbox(session, user) or create_sandbox(session, user)


# Demo-Zielsystem -------------------------------------------------------------------------
def clear_demo_records(namespaces: list[str]) -> None:
    """Löscht die Datensätze gelöschter Mandanten im Demo-Zielsystem (best effort).

    Bleibt dabei etwas liegen, löscht das Demo-Zielsystem es nach Ablauf seiner Aufbewahrungsfrist.
    """
    if not namespaces:
        return
    headers = {"Authorization": f"Bearer {settings.demo_target_token}"} if settings.demo_target_token else {}
    base = settings.demo_target_base_url.rstrip("/")
    try:
        with httpx.Client(timeout=5, follow_redirects=False) as client:
            for namespace in namespaces:
                client.delete(f"{base}/records", params={"tenant": namespace}, headers=headers)
    except httpx.HTTPError as exc:
        logger.warning("Demo-Zielsystem nicht erreichbar, Datensätze bleiben bis zur Fristlöschung: %s",
                       exc.__class__.__name__)


# Löschen ---------------------------------------------------------------------------------
def delete_tenant(session: Session, tenant: Tenant, *, commit: bool = True) -> str | None:
    """Löscht einen Mandanten mit allen Daten. Liefert den Namensraum im Demo-Zielsystem."""
    tid = tenant.id
    namespace = tenant.demo_namespace
    use_case_ids = select(UseCase.id).where(UseCase.tenant_id == tid)
    for statement in (
        delete(Correction).where(Correction.tenant_id == tid),
        delete(Delivery).where(Delivery.tenant_id == tid),
        delete(Job).where(Job.tenant_id == tid),
        delete(Mailbox).where(Mailbox.tenant_id == tid),
        delete(UseCaseVersion).where(UseCaseVersion.use_case_id.in_(use_case_ids)),
        delete(UseCase).where(UseCase.tenant_id == tid),
        delete(Connector).where(Connector.tenant_id == tid),
        delete(ApiKey).where(ApiKey.tenant_id == tid),
        delete(Invite).where(Invite.tenant_id == tid),
        delete(Membership).where(Membership.tenant_id == tid),
        delete(AuditLog).where(AuditLog.tenant_id == tid),
        delete(Tenant).where(Tenant.id == tid),
    ):
        session.exec(statement)  # type: ignore[call-overload]
    if commit:
        session.commit()
    return namespace


def delete_user_record(session: Session, user: User) -> None:
    """Entfernt den Benutzer; Verweise in fremden Mandanten werden anonymisiert."""
    uid = user.id
    for statement in (
        update(AuditLog).where(AuditLog.user_id == uid).values(user_id=None, actor="gelöschter Benutzer"),
        update(ApiKey).where(ApiKey.created_by == uid).values(created_by=None),
        update(UseCaseVersion).where(UseCaseVersion.created_by == uid).values(created_by=None),
        update(Job).where(Job.reviewed_by == uid).values(reviewed_by=None),
        update(Correction).where(Correction.user_id == uid).values(user_id=None),
        update(Invite).where(Invite.created_by == uid).values(created_by=None),
        update(Invite).where(Invite.accepted_by == uid).values(accepted_by=None),
        update(Tenant).where(Tenant.owner_user_id == uid).values(owner_user_id=None),
        delete(Membership).where(Membership.user_id == uid),
        delete(User).where(User.id == uid),
    ):
        session.exec(statement)  # type: ignore[call-overload]


def delete_account(session: Session, user: User) -> list[str]:
    """Konto löschen: alle Sandboxen, deren einziger Admin der Benutzer ist, dann den Benutzer.

    Liefert die Namensräume gelöschter Mandanten im Demo-Zielsystem.
    """
    namespaces: list[str] = []
    rows = session.exec(
        select(Membership, Tenant).where(Membership.user_id == user.id, Membership.tenant_id == Tenant.id)
    ).all()
    for membership, tenant in rows:
        if not tenant.is_sandbox or membership.role != Role.ADMIN:
            continue
        if admin_count(session, tenant.id) == 1:
            namespace = delete_tenant(session, tenant, commit=False)
            if namespace:
                namespaces.append(namespace)
    delete_user_record(session, user)
    session.commit()
    return namespaces


__all__ = [
    "admin_count",
    "clear_demo_records",
    "create_sandbox",
    "delete_account",
    "delete_tenant",
    "delete_user_record",
    "demo_namespace",
    "ensure_sandbox",
    "get_membership",
    "is_customer",
    "lock_tenant",
    "member_count",
    "new_namespace",
    "owned_sandbox",
    "revoke_sessions",
]
