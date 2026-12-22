"""Legt den Demo-Mandanten an. Mehrfaches Ausführen ändert nichts Bestehendes."""
from __future__ import annotations

import secrets
from dataclasses import dataclass

from sqlmodel import Session, select

from ..db import Connector, ConnectorType, Role, Tenant, UseCase, User
from ..security import hash_password
from ..services.usecases import save_version
from .usecases import DEMO_CONNECTORS, DEMO_USE_CASES, with_connector_ids


@dataclass
class SeedResult:
    tenant_id: int
    superadmin_email: str
    superadmin_password: str | None  # nur gesetzt, wenn neu angelegt
    admin_email: str
    admin_password: str | None
    created: list[str]


def _user(session: Session, email: str, role: Role, tenant_id: int | None, name: str, password: str | None):
    existing = session.exec(select(User).where(User.email == email)).first()
    if existing:
        return existing, None
    password = password or secrets.token_urlsafe(12)
    user = User(email=email, role=role, tenant_id=tenant_id, name=name, password_hash=hash_password(password))
    session.add(user)
    session.commit()
    return user, password


def seed_demo(
    session: Session,
    *,
    superadmin_email: str = "admin@inbound.local",
    superadmin_password: str | None = None,
    tenant_slug: str = "demo",
    admin_email: str = "demo@inbound.local",
    admin_password: str | None = None,
    model_id: str | None = None,
) -> SeedResult:
    created: list[str] = []
    tenant = session.exec(select(Tenant).where(Tenant.slug == tenant_slug)).first()
    if tenant is None:
        tenant = Tenant(name="Demo GmbH", slug=tenant_slug,
                        settings={"sender_name": "Demo GmbH", "signature": "Ihr Team der Demo GmbH"})
        session.add(tenant)
        session.commit()
        session.refresh(tenant)
        created.append(f"Mandant {tenant_slug}")

    _, sa_password = _user(session, superadmin_email, Role.SUPERADMIN, None, "Superadmin", superadmin_password)
    if sa_password:
        created.append(f"Superadmin {superadmin_email}")
    _, admin_pw = _user(session, admin_email, Role.ADMIN, tenant.id, "Demo-Admin", admin_password)
    if admin_pw:
        created.append(f"Admin {admin_email}")

    ids_by_name: dict[str, int] = {}
    for spec in DEMO_CONNECTORS:
        connector = session.exec(
            select(Connector).where(Connector.tenant_id == tenant.id, Connector.name == spec["name"])
        ).first()
        if connector is None:
            connector = Connector(tenant_id=tenant.id, name=spec["name"], type=ConnectorType(spec["type"]),
                                  config=spec["config"])
            session.add(connector)
            session.commit()
            session.refresh(connector)
            created.append(f"Konnektor {spec['name']}")
        ids_by_name[connector.name] = connector.id

    for spec in DEMO_USE_CASES:
        use_case = session.exec(
            select(UseCase).where(UseCase.tenant_id == tenant.id, UseCase.slug == spec["slug"])
        ).first()
        if use_case is not None:
            continue
        use_case = UseCase(tenant_id=tenant.id, name=spec["name"], slug=spec["slug"], description=spec["description"])
        session.add(use_case)
        session.commit()
        session.refresh(use_case)
        config = with_connector_ids(spec, ids_by_name)
        if model_id:
            config["default_model"] = model_id
        save_version(session, use_case, config, user_id=None, note="Demo-Vorlage", first=True)
        created.append(f"Use-Case {spec['slug']}")

    return SeedResult(tenant.id, superadmin_email, sa_password, admin_email, admin_pw, created)


__all__ = ["SeedResult", "seed_demo"]
