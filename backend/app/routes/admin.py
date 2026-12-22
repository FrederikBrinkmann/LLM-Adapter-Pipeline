"""Mandanten (Superadmin), Benutzer und API-Keys (Admin des Mandanten)."""
from __future__ import annotations

import re
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlmodel import select

from ..audit import audit_principal
from ..db import ApiKey, Role, Tenant, User, utcnow
from ..deps import AdminPrincipal, DbSession, SuperadminPrincipal
from ..security import generate_api_key, hash_password
from .serializers import api_key_out, tenant_out, user_out

router = APIRouter(tags=["admin"])

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")
# Auch interne Domains wie firma.local zulassen (On-Premises)
EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"


# Mandanten ------------------------------------------------------------------------------
class TenantCreate(BaseModel):
    name: str = Field(min_length=2)
    slug: str
    settings: dict[str, Any] = Field(default_factory=dict)
    admin_email: Optional[str] = Field(default=None, pattern=EMAIL_PATTERN)
    admin_password: Optional[str] = None


class TenantUpdate(BaseModel):
    name: Optional[str] = None
    active: Optional[bool] = None
    settings: Optional[dict[str, Any]] = None


@router.get("/tenants")
def list_tenants(principal: SuperadminPrincipal, session: DbSession) -> list[dict]:
    return [tenant_out(t) for t in session.exec(select(Tenant).order_by(Tenant.name)).all()]


@router.post("/tenants", status_code=201)
def create_tenant(body: TenantCreate, principal: SuperadminPrincipal, session: DbSession) -> dict:
    if not SLUG.match(body.slug):
        raise HTTPException(422, "Kürzel: Kleinbuchstaben, Ziffern und Bindestrich")
    if session.exec(select(Tenant).where(Tenant.slug == body.slug)).first():
        raise HTTPException(409, "Kürzel ist schon vergeben")
    tenant = Tenant(name=body.name, slug=body.slug, settings=body.settings)
    session.add(tenant)
    session.commit()
    session.refresh(tenant)
    if body.admin_email:
        _create_user(session, tenant.id, body.admin_email, body.admin_password, Role.ADMIN, "")
    audit_principal(session, principal, "tenant.created", tenant_id=tenant.id, target_type="tenant",
                    target_id=tenant.id, details={"slug": tenant.slug})
    return tenant_out(tenant)


@router.patch("/tenants/{tenant_id}")
def update_tenant(tenant_id: int, body: TenantUpdate, principal: SuperadminPrincipal, session: DbSession) -> dict:
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(404, "Mandant nicht gefunden")
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(tenant, key, value)
    session.add(tenant)
    session.commit()
    audit_principal(session, principal, "tenant.updated", tenant_id=tenant.id, target_type="tenant",
                    target_id=tenant.id, details=body.model_dump(exclude_none=True, exclude={"settings"}))
    return tenant_out(tenant)


@router.patch("/tenant/settings", summary="Einstellungen des eigenen Mandanten (Absendername, Signatur)")
def update_own_settings(body: dict[str, Any], principal: AdminPrincipal, session: DbSession) -> dict:
    tenant = session.get(Tenant, principal.tenant_id)
    allowed = {k: v for k, v in body.items() if k in {"sender_name", "signature", "sender_email", "language"}}
    tenant.settings = {**(tenant.settings or {}), **allowed}
    session.add(tenant)
    session.commit()
    audit_principal(session, principal, "tenant.settings_updated", target_type="tenant", target_id=tenant.id,
                    details={"keys": sorted(allowed)})
    return tenant_out(tenant)


# Benutzer ------------------------------------------------------------------------------
class UserCreate(BaseModel):
    email: str = Field(pattern=EMAIL_PATTERN)
    name: str = ""
    role: Role = Role.REVIEWER
    password: str = Field(min_length=10)


class UserUpdate(BaseModel):
    name: Optional[str] = None
    role: Optional[Role] = None
    active: Optional[bool] = None
    password: Optional[str] = Field(default=None, min_length=10)


def _create_user(session, tenant_id: int | None, email: str, password: str | None, role: Role, name: str) -> User:
    email = email.strip().lower()
    if session.exec(select(User).where(User.email == email)).first():
        raise HTTPException(409, "E-Mail ist schon vergeben")
    if not password or len(password) < 10:
        raise HTTPException(422, "Passwort: mindestens 10 Zeichen")
    user = User(tenant_id=tenant_id, email=email, name=name, role=role, password_hash=hash_password(password))
    session.add(user)
    session.commit()
    session.refresh(user)
    return user


@router.get("/users")
def list_users(principal: AdminPrincipal, session: DbSession) -> list[dict]:
    users = session.exec(select(User).where(User.tenant_id == principal.tenant_id).order_by(User.email)).all()
    return [user_out(u) for u in users]


@router.post("/users", status_code=201)
def create_user(body: UserCreate, principal: AdminPrincipal, session: DbSession) -> dict:
    if body.role == Role.SUPERADMIN:
        raise HTTPException(403, "Superadmins werden nicht über einen Mandanten angelegt")
    user = _create_user(session, principal.tenant_id, body.email, body.password, body.role, body.name)
    audit_principal(session, principal, "user.created", target_type="user", target_id=user.id,
                    details={"email": user.email, "role": user.role})
    return user_out(user)


@router.patch("/users/{user_id}")
def update_user(user_id: int, body: UserUpdate, principal: AdminPrincipal, session: DbSession) -> dict:
    user = session.get(User, user_id)
    if user is None or user.tenant_id != principal.tenant_id:
        raise HTTPException(404, "Benutzer nicht gefunden")
    if body.role == Role.SUPERADMIN:
        raise HTTPException(403, "Nicht erlaubt")
    if user.id == principal.user_id and (body.active is False or (body.role and body.role != user.role)):
        raise HTTPException(400, "Eigene Rolle oder Aktivierung kann man nicht selbst ändern")
    data = body.model_dump(exclude_none=True)
    if "password" in data:
        user.password_hash = hash_password(data.pop("password"))
    for key, value in data.items():
        setattr(user, key, value)
    session.add(user)
    session.commit()
    audit_principal(session, principal, "user.updated", target_type="user", target_id=user.id,
                    details={k: str(v) for k, v in data.items()})
    return user_out(user)


# API-Keys ------------------------------------------------------------------------------
class ApiKeyCreate(BaseModel):
    name: str = Field(min_length=2, max_length=80)


@router.get("/api-keys")
def list_api_keys(principal: AdminPrincipal, session: DbSession) -> list[dict]:
    keys = session.exec(select(ApiKey).where(ApiKey.tenant_id == principal.tenant_id).order_by(ApiKey.id.desc())).all()
    return [api_key_out(k) for k in keys]


@router.post("/api-keys", status_code=201, summary="Neuen API-Key erzeugen; der Klartext wird nur einmal gezeigt")
def create_api_key(body: ApiKeyCreate, principal: AdminPrincipal, session: DbSession) -> dict:
    raw, prefix, key_hash = generate_api_key()
    key = ApiKey(tenant_id=principal.tenant_id, name=body.name, prefix=prefix, key_hash=key_hash,
                 created_by=principal.user_id)
    session.add(key)
    session.commit()
    session.refresh(key)
    audit_principal(session, principal, "api_key.created", target_type="api_key", target_id=key.id,
                    details={"name": key.name, "prefix": prefix})
    return {**api_key_out(key), "key": raw}


@router.delete("/api-keys/{key_id}")
def revoke_api_key(key_id: int, principal: AdminPrincipal, session: DbSession) -> dict:
    key = session.get(ApiKey, key_id)
    if key is None or key.tenant_id != principal.tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "API-Key nicht gefunden")
    key.revoked_at = key.revoked_at or utcnow()
    session.add(key)
    session.commit()
    audit_principal(session, principal, "api_key.revoked", target_type="api_key", target_id=key.id)
    return api_key_out(key)
