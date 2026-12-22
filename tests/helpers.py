from __future__ import annotations

from sqlmodel import select

from backend.app.db import Membership, Role, Tenant, User, get_session
from backend.app.security import create_access_token


def make_user(email: str, *, issuer: str | None = None, sub: str | None = None, superadmin: bool = False,
              terms: str | None = None, name: str = "") -> User:
    with get_session() as session:
        user = User(email=email, issuer=issuer, subject=sub, is_superadmin=superadmin, terms_version=terms, name=name)
        session.add(user)
        session.commit()
        session.refresh(user)
        return user


def add_member(user: User, tenant_id: int, role: Role) -> None:
    with get_session() as session:
        session.add(Membership(tenant_id=tenant_id, user_id=user.id, role=role))
        session.commit()


def bearer(user: User, tenant: str | None = None) -> dict[str, str]:
    """Sitzungs-Token mit der aktuellen Sitzungsepoche des Benutzers."""
    with get_session() as session:
        epoch = session.get(User, user.id).session_epoch
    headers = {"Authorization": f"Bearer {create_access_token(user.id, {'sev': epoch})}"}
    if tenant:
        headers["X-Tenant"] = tenant
    return headers


def tenant_by_slug(slug: str) -> Tenant:
    with get_session() as session:
        return session.exec(select(Tenant).where(Tenant.slug == slug)).one()


def new_tenant(slug: str, *, sandbox: bool = False, owner: User | None = None) -> Tenant:
    with get_session() as session:
        tenant = Tenant(name=slug.title(), slug=slug, is_sandbox=sandbox, owner_user_id=owner.id if owner else None,
                        demo_namespace=f"ns_{slug}")
        session.add(tenant)
        session.commit()
        session.refresh(tenant)
        return tenant
