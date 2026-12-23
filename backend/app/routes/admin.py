"""Mandanten (Superadmin), Benutzer und API-Keys (Admin des Mandanten)."""
from __future__ import annotations

import re
from typing import Any, Optional

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field
from sqlmodel import select

from ..audit import audit_principal
from ..config import settings
from ..db import ApiKey, Membership, Role, Tenant, User, utcnow
from ..deps import AdminPrincipal, DbSession, PasswordMode, SuperadminPrincipal
from ..security import generate_api_key, hash_password
from ..llm.registry import get_model
from ..services import model_access
from ..services.limits import enforce, limits_overview
from ..services.tenants import clear_demo_records, delete_tenant, new_namespace, revoke_sessions
from .members import EMAIL_PATTERN, create_invite
from .serializers import api_key_out, tenant_out, user_out

router = APIRouter(tags=["admin"])

SLUG = re.compile(r"^[a-z0-9][a-z0-9-]{1,40}$")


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
    tenant = Tenant(name=body.name, slug=body.slug, settings=body.settings, demo_namespace=new_namespace())
    session.add(tenant)
    session.commit()
    session.refresh(tenant)
    result = tenant_out(tenant)
    if body.admin_email:
        if settings.auth_mode == "password":
            _create_user(session, tenant.id, body.admin_email, body.admin_password, Role.ADMIN, "")
        else:
            # Im OIDC-Betrieb gibt es keine Passwörter: der erste Admin bekommt eine Einladung
            invite, link = create_invite(session, tenant, body.admin_email, Role.ADMIN, principal.user_id)
            result["invite_link"] = link
    audit_principal(session, principal, "tenant.created", tenant_id=tenant.id, target_type="tenant",
                    target_id=tenant.id, details={"slug": tenant.slug})
    return result


@router.delete("/tenants/{tenant_id}", summary="Mandanten mit allen Daten löschen (Superadmin)")
def remove_tenant(tenant_id: int, principal: SuperadminPrincipal, session: DbSession) -> dict:
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(404, "Mandant nicht gefunden")
    slug = tenant.slug
    namespace = delete_tenant(session, tenant)
    clear_demo_records([namespace] if namespace else [])
    audit_principal(session, principal, "tenant.deleted", tenant_id=None, target_type="tenant", target_id=tenant_id,
                    details={"slug": slug})
    return {"ok": True}


@router.patch("/tenants/{tenant_id}")
def update_tenant(tenant_id: int, body: TenantUpdate, principal: SuperadminPrincipal, session: DbSession) -> dict:
    tenant = session.get(Tenant, tenant_id)
    if tenant is None:
        raise HTTPException(404, "Mandant nicht gefunden")
    deactivated = tenant.active and body.active is False
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(tenant, key, value)
    session.add(tenant)
    if deactivated:  # Sitzungen der Mitglieder enden, auch wenn sie noch anderen Mandanten angehören
        for member_id in session.exec(select(Membership.user_id).where(Membership.tenant_id == tenant.id)).all():
            revoke_sessions(session, member_id)
    session.commit()
    audit_principal(session, principal, "tenant.updated", tenant_id=tenant.id, target_type="tenant",
                    target_id=tenant.id, details=body.model_dump(exclude_none=True, exclude={"settings"}))
    return tenant_out(tenant)


class SpamFilterSettings(BaseModel):
    enabled: bool = True
    threshold: int = Field(default=70, ge=10, le=100)
    suspect_threshold: int = Field(default=40, ge=5, le=100)


DOMAIN = re.compile(r"^(?=.{3,253}$)(?:[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?\.)+[a-z]{2,63}$")


def _url_allowlist(value: Any) -> list[str]:
    items = value if isinstance(value, list) else str(value or "").replace(",", "\n").split("\n")
    domains = []
    for item in items[:100]:
        domain = str(item).strip().lower().removeprefix("https://").removeprefix("http://").split("/")[0]
        if not domain:
            continue
        if not DOMAIN.match(domain):
            raise HTTPException(422, f"Keine gültige Domain: {domain[:80]}")
        domains.append(domain)
    return sorted(set(domains))


@router.patch("/tenant/settings", summary="Einstellungen des eigenen Mandanten (Absendername, Signatur, Spamfilter)")
def update_own_settings(body: dict[str, Any], principal: AdminPrincipal, session: DbSession) -> dict:
    tenant = session.get(Tenant, principal.tenant_id)
    allowed: dict[str, Any] = {k: str(v)[:2000] for k, v in body.items()
                               if k in {"sender_name", "signature", "sender_email", "language"}}
    if "spam_filter" in body:
        try:
            spam = SpamFilterSettings.model_validate(body["spam_filter"] or {})
        except ValueError as exc:
            raise HTTPException(422, "Spamfilter: ungültige Werte") from exc
        if spam.suspect_threshold > spam.threshold:
            raise HTTPException(422, "Spamfilter: Verdachts-Schwelle muss unter der Spam-Schwelle liegen")
        allowed["spam_filter"] = spam.model_dump()
    if "url_allowlist" in body:
        allowed["url_allowlist"] = _url_allowlist(body["url_allowlist"])
    for flag in ("professional_secrecy", "ai_header", "ai_footer"):
        # professional_secrecy: Berufsgeheimnisträger, nur lokale Modelle (services/model_access.py)
        # ai_header / ai_footer: Kennzeichnung von KI-Entwürfen beim Versand (services/replies.py)
        if flag in body:
            if not isinstance(body[flag], bool):
                raise HTTPException(422, f"{flag}: true oder false")
            allowed[flag] = body[flag]
    tenant.settings = {**(tenant.settings or {}), **allowed}
    session.add(tenant)
    session.commit()
    audit_principal(session, principal, "tenant.settings_updated", target_type="tenant", target_id=tenant.id,
                    details={"keys": sorted(allowed),
                             **{k: allowed[k] for k in ("professional_secrecy", "ai_header", "ai_footer") if k in allowed}})
    return tenant_out(tenant)


class ModelOptIn(BaseModel):
    acknowledged: bool = Field(description="Muss true sein: der Hinweistext aus GET /models wurde bestätigt")


@router.post("/tenant/model-opt-ins/{model_id}", summary="Externes Sprachmodell für den Mandanten freigeben")
def opt_in_model(model_id: str, body: ModelOptIn, principal: AdminPrincipal, session: DbSession) -> dict:
    tenant = session.get(Tenant, principal.tenant_id)
    try:
        model = get_model(model_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    if model.config.data_location == "local":
        raise HTTPException(422, "Lokale Modelle brauchen keine Freigabe")
    if model_access.professional_secrecy(tenant):
        raise HTTPException(409, {"code": "professional_secrecy",
                                  "message": "Berufsgeheimnisträger: externe Modelle sind ausgeschlossen"})
    if not body.acknowledged:
        raise HTTPException(422, {"code": "acknowledgement_required", "message": model_access.opt_in_text(model.config)})
    entry = model_access.record_opt_in(tenant, model.config, principal.user_id)
    session.add(tenant)
    session.commit()
    audit_principal(session, principal, "tenant.model_opt_in", target_type="tenant", target_id=tenant.id,
                    details={"model_id": model_id, "location": entry["location"], "text": entry["text"]})
    return tenant_out(tenant)


@router.delete("/tenant/model-opt-ins/{model_id}", summary="Freigabe eines externen Sprachmodells zurücknehmen")
def withdraw_model(model_id: str, principal: AdminPrincipal, session: DbSession) -> dict:
    tenant = session.get(Tenant, principal.tenant_id)
    if not model_access.withdraw_opt_in(tenant, model_id):
        raise HTTPException(404, "Keine Freigabe für dieses Modell")
    session.add(tenant)
    session.commit()
    audit_principal(session, principal, "tenant.model_opt_out", target_type="tenant", target_id=tenant.id,
                    details={"model_id": model_id})
    return tenant_out(tenant)


@router.get("/tenant/limits", summary="Grenzen und Verbrauch des Mandanten")
def tenant_limits(principal: AdminPrincipal, session: DbSession) -> dict:
    return limits_overview(session, principal.tenant) if principal.tenant else {}


# Passwort-Benutzer (nur lokale Entwicklung) -----------------------------------------------
class UserCreate(BaseModel):
    email: str = Field(pattern=EMAIL_PATTERN)
    name: str = ""
    role: Role = Role.REVIEWER
    password: str = Field(min_length=10)


def _create_user(session, tenant_id: int | None, email: str, password: str | None, role: Role, name: str) -> User:
    email = email.strip().lower()
    if session.exec(select(User).where(User.email == email, User.issuer == None)).first():  # noqa: E711
        raise HTTPException(409, "E-Mail ist schon vergeben")
    if not password or len(password) < 10:
        raise HTTPException(422, "Passwort: mindestens 10 Zeichen")
    user = User(email=email, name=name, password_hash=hash_password(password), is_superadmin=role == Role.SUPERADMIN)
    session.add(user)
    session.commit()
    session.refresh(user)
    if tenant_id is not None and role != Role.SUPERADMIN:
        session.add(Membership(tenant_id=tenant_id, user_id=user.id, role=role))
        session.commit()
    return user


@router.post("/users", status_code=201, dependencies=[PasswordMode],
             summary="Benutzer mit Passwort anlegen (nur LLM_PIPELINE_AUTH_MODE=password)")
def create_user(body: UserCreate, principal: AdminPrincipal, session: DbSession) -> dict:
    if body.role == Role.SUPERADMIN:
        raise HTTPException(403, "Superadmins werden nicht über einen Mandanten angelegt")
    enforce(session, principal.tenant, "max_members")
    user = _create_user(session, principal.tenant_id, body.email, body.password, body.role, body.name)
    audit_principal(session, principal, "user.created", target_type="user", target_id=user.id,
                    details={"role": body.role.value})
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
    enforce(session, principal.tenant, "max_api_keys")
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
