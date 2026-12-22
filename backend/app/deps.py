"""FastAPI-Dependencies: Anmeldung, Mandant und Rollen."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Optional

import jwt
from fastapi import Depends, Header, HTTPException, status
from sqlmodel import Session, select

from .db import ApiKey, Role, Tenant, User, session_dependency, utcnow
from .security import decode_access_token, hash_api_key

DbSession = Annotated[Session, Depends(session_dependency)]

_UNAUTHORIZED = HTTPException(
    status_code=status.HTTP_401_UNAUTHORIZED,
    detail="Nicht angemeldet",
    headers={"WWW-Authenticate": "Bearer"},
)


@dataclass
class Principal:
    """Wer eine Anfrage stellt: ein Benutzer oder ein API-Key."""

    tenant: Tenant | None
    user: User | None = None
    api_key: ApiKey | None = None

    @property
    def role(self) -> Role | None:
        return self.user.role if self.user else None

    @property
    def actor(self) -> str:
        if self.user:
            return self.user.email
        if self.api_key:
            return f"api-key:{self.api_key.prefix}"
        return "system"

    @property
    def user_id(self) -> int | None:
        return self.user.id if self.user else None

    @property
    def tenant_id(self) -> int:
        if self.tenant is None or self.tenant.id is None:
            raise HTTPException(status.HTTP_400_BAD_REQUEST, "Kein Mandant gewählt (Header X-Tenant)")
        return self.tenant.id


def _user_from_token(session: Session, authorization: str | None) -> User | None:
    if not authorization or not authorization.lower().startswith("bearer "):
        return None
    token = authorization.split(" ", 1)[1].strip()
    try:
        payload = decode_access_token(token)
    except jwt.PyJWTError:
        raise _UNAUTHORIZED from None
    user = session.get(User, int(payload.get("sub", 0)))
    if user is None or not user.active:
        raise _UNAUTHORIZED
    return user


def _resolve_tenant(session: Session, user: User, tenant_header: str | None) -> Tenant | None:
    if user.role == Role.SUPERADMIN:
        if not tenant_header:
            return None
        query = select(Tenant).where(Tenant.slug == tenant_header)
        if tenant_header.isdigit():
            query = select(Tenant).where(Tenant.id == int(tenant_header))
        tenant = session.exec(query).first()
        if tenant is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "Mandant nicht gefunden")
        return tenant
    tenant = session.get(Tenant, user.tenant_id) if user.tenant_id else None
    if tenant is None or not tenant.active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Mandant ist deaktiviert")
    return tenant


def get_principal(
    session: DbSession,
    authorization: Annotated[Optional[str], Header()] = None,
    x_api_key: Annotated[Optional[str], Header()] = None,
    x_tenant: Annotated[Optional[str], Header()] = None,
) -> Principal:
    if x_api_key:
        key = session.exec(select(ApiKey).where(ApiKey.key_hash == hash_api_key(x_api_key))).first()
        if key is None or key.revoked_at is not None:
            raise _UNAUTHORIZED
        tenant = session.get(Tenant, key.tenant_id)
        if tenant is None or not tenant.active:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Mandant ist deaktiviert")
        key.last_used_at = utcnow()
        session.add(key)
        session.commit()
        return Principal(tenant=tenant, api_key=key)
    user = _user_from_token(session, authorization)
    if user is None:
        raise _UNAUTHORIZED
    return Principal(tenant=_resolve_tenant(session, user, x_tenant), user=user)


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]


def require_user(principal: CurrentPrincipal) -> Principal:
    if principal.user is None:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Nur für angemeldete Benutzer")
    return principal


def require_tenant(principal: CurrentPrincipal) -> Principal:
    principal.tenant_id  # wirft 400, wenn kein Mandant gewählt ist
    return principal


def require_role(*roles: Role):
    allowed = set(roles) | {Role.SUPERADMIN}

    def _check(principal: CurrentPrincipal) -> Principal:
        if principal.user is None or principal.user.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung")
        return principal

    return _check


UserPrincipal = Annotated[Principal, Depends(require_user)]
TenantPrincipal = Annotated[Principal, Depends(require_tenant)]
AdminPrincipal = Annotated[Principal, Depends(require_role(Role.ADMIN))]
ReviewerPrincipal = Annotated[Principal, Depends(require_role(Role.ADMIN, Role.REVIEWER))]
SuperadminPrincipal = Annotated[Principal, Depends(require_role())]


__all__ = [
    "AdminPrincipal",
    "CurrentPrincipal",
    "DbSession",
    "Principal",
    "ReviewerPrincipal",
    "SuperadminPrincipal",
    "TenantPrincipal",
    "UserPrincipal",
    "get_principal",
    "require_role",
]
