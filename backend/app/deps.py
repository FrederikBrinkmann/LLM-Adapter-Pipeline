"""FastAPI-Dependencies: Anmeldung, CSRF-Schutz, Mandant und Rollen."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Optional

import jwt
from fastapi import Depends, Header, HTTPException, Request, status
from sqlmodel import Session, select

from .config import settings
from .db import ApiKey, Membership, Role, Tenant, User, session_dependency, utcnow
from .oidc import staff_allowlisted
from .security import decode_access_token, hash_api_key

DbSession = Annotated[Session, Depends(session_dependency)]

CSRF_HEADER = "X-Requested-With"
CSRF_VALUE = "inbound-lab"
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})


def api_error(status_code: int, code: str, message: str) -> HTTPException:
    """Fehler mit festem Code, auf den die Oberfläche reagieren kann."""
    return HTTPException(status_code, {"code": code, "message": message})


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail={"code": "not_authenticated", "message": "Nicht angemeldet"},
        headers={"WWW-Authenticate": "Bearer"},
    )


@dataclass
class Principal:
    """Wer eine Anfrage stellt: ein Benutzer oder ein API-Key."""

    tenant: Tenant | None
    user: User | None = None
    api_key: ApiKey | None = None
    membership_role: Role | None = None
    via_cookie: bool = False

    @property
    def role(self) -> Role | None:
        if self.user is None:
            return None
        if self.user.is_superadmin:
            return Role.SUPERADMIN
        return self.membership_role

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
            raise api_error(status.HTTP_400_BAD_REQUEST, "no_tenant", "Kein Mandant gewählt (Header X-Tenant)")
        return self.tenant.id


# CSRF ------------------------------------------------------------------------------------
def check_csrf(request: Request) -> None:
    """Gilt für Anfragen, die sich über das Sitzungs-Cookie anmelden.

    Ein fremde Seite kann zwar Formulare an uns schicken, aber keine eigenen Header setzen,
    ohne dass der Browser vorher per CORS fragt (und das erlauben wir nicht).
    """
    if request.method not in UNSAFE_METHODS:
        return
    if request.headers.get(CSRF_HEADER) != CSRF_VALUE:
        raise api_error(status.HTTP_403_FORBIDDEN, "csrf", "Anfrage ohne gültigen Herkunftsnachweis abgelehnt")
    origin = request.headers.get("origin")
    if origin and origin.rstrip("/") != settings.public_origin:
        raise api_error(status.HTTP_403_FORBIDDEN, "csrf", "Anfrage von fremder Herkunft abgelehnt")


# Benutzer ----------------------------------------------------------------------------------
def _session_token(request: Request, authorization: str | None) -> tuple[str | None, bool]:
    # Bearer-Token nur im Passwort-Modus (lokale Entwicklung, Tests, Skripte)
    if settings.auth_mode == "password" and authorization and authorization.lower().startswith("bearer "):
        return authorization.split(" ", 1)[1].strip(), False
    cookie = request.cookies.get(settings.session_cookie_name)
    return (cookie, True) if cookie else (None, False)


def user_from_request(session: Session, request: Request, authorization: str | None) -> tuple[User | None, bool]:
    token, via_cookie = _session_token(request, authorization)
    if not token:
        return None, False
    try:
        payload = decode_access_token(token)
        user_id = int(payload.get("sub", 0))
        epoch = int(payload.get("sev", 0))
    except (jwt.PyJWTError, ValueError, TypeError):
        raise _unauthorized() from None
    user = session.get(User, user_id)
    if user is None or not user.active:
        raise _unauthorized()
    if epoch != (user.session_epoch or 0):
        raise _unauthorized()  # abgemeldet, Rolle geändert oder entfernt: ältere Sitzungen gelten nicht mehr
    if settings.auth_mode == "oidc" and user.issuer is None:
        raise _unauthorized()  # Passwort-Benutzer gibt es im OIDC-Betrieb nicht
    if user.issuer and user.issuer == settings.oidc_staff_issuer:
        # Team-Konten: Allowlist bei jeder Anfrage, nicht nur bei der Anmeldung
        if not user.is_superadmin or not staff_allowlisted(user.subject, payload.get("usr")):
            raise _unauthorized()
    return user, via_cookie


def terms_accepted(user: User) -> bool:
    """Kunden müssen die aktuelle Fassung der Nutzungsbedingungen bestätigt haben.

    Ausgenommen sind Superadmins (RAUM5-Team) und Passwort-Benutzer der lokalen Entwicklung.
    """
    if user.is_superadmin or user.issuer is None:
        return True
    return user.terms_version == settings.terms_version


def memberships_of(session: Session, user: User) -> list[tuple[Membership, Tenant]]:
    rows = session.exec(
        select(Membership, Tenant)
        .where(Membership.user_id == user.id, Membership.tenant_id == Tenant.id)
        .order_by(Tenant.name)
    ).all()
    return [(m, t) for m, t in rows]


def _match(tenant: Tenant, ref: str) -> bool:
    return tenant.slug == ref or (ref.isdigit() and tenant.id == int(ref))


def resolve_tenant(
    session: Session, user: User, tenant_header: str | None, *, strict: bool = True
) -> tuple[Tenant | None, Role | None]:
    if user.is_superadmin:
        if not tenant_header:
            return None, None
        query = select(Tenant).where(Tenant.slug == tenant_header)
        if tenant_header.isdigit():
            query = select(Tenant).where(Tenant.id == int(tenant_header))
        tenant = session.exec(query).first()
        if tenant is None:
            if strict:
                raise api_error(status.HTTP_404_NOT_FOUND, "tenant_forbidden", "Mandant nicht gefunden")
            return None, None
        return tenant, None

    rows = memberships_of(session, user)
    if tenant_header:
        for membership, tenant in rows:
            if _match(tenant, tenant_header):
                if not tenant.active:
                    if strict:
                        raise api_error(status.HTTP_403_FORBIDDEN, "tenant_inactive", "Mandant ist deaktiviert")
                    break
                return tenant, membership.role
        else:
            if strict:
                raise api_error(status.HTTP_403_FORBIDDEN, "tenant_forbidden", "Kein Zugriff auf diesen Mandanten")
    active = [(m, t) for m, t in rows if t.active]
    if not active:
        return None, None
    # Ohne Wahl: die eigene Sandbox, sonst der erste Mandant
    own = [(m, t) for m, t in active if t.owner_user_id == user.id]
    membership, tenant = (own or active)[0]
    return tenant, membership.role


def _api_key_principal(session: Session, x_api_key: str) -> Principal:
    key = session.exec(select(ApiKey).where(ApiKey.key_hash == hash_api_key(x_api_key))).first()
    if key is None or key.revoked_at is not None:
        raise _unauthorized()
    tenant = session.get(Tenant, key.tenant_id)
    if tenant is None or not tenant.active:
        raise HTTPException(status.HTTP_403_FORBIDDEN, "Mandant ist deaktiviert")
    key.last_used_at = utcnow()
    session.add(key)
    session.commit()
    return Principal(tenant=tenant, api_key=key)


def get_principal(
    request: Request,
    session: DbSession,
    authorization: Annotated[Optional[str], Header()] = None,
    x_api_key: Annotated[Optional[str], Header()] = None,
    x_tenant: Annotated[Optional[str], Header()] = None,
) -> Principal:
    if x_api_key:
        return _api_key_principal(session, x_api_key)
    user, via_cookie = user_from_request(session, request, authorization)
    if user is None:
        raise _unauthorized()
    if via_cookie:
        check_csrf(request)
    if not terms_accepted(user):
        raise api_error(status.HTTP_403_FORBIDDEN, "terms_required",
                        "Bitte zuerst die Nutzungsbedingungen von Inbound Lab akzeptieren")
    tenant, role = resolve_tenant(session, user, x_tenant)
    return Principal(tenant=tenant, user=user, membership_role=role, via_cookie=via_cookie)


def get_account_principal(
    request: Request,
    session: DbSession,
    authorization: Annotated[Optional[str], Header()] = None,
    x_tenant: Annotated[Optional[str], Header()] = None,
) -> Principal:
    """Angemeldeter Benutzer, auch ohne bestätigte Nutzungsbedingungen (me, Zustimmung, Konto löschen)."""
    user, via_cookie = user_from_request(session, request, authorization)
    if user is None:
        raise _unauthorized()
    if via_cookie:
        check_csrf(request)
    tenant, role = resolve_tenant(session, user, x_tenant, strict=False) if terms_accepted(user) else (None, None)
    return Principal(tenant=tenant, user=user, membership_role=role, via_cookie=via_cookie)


CurrentPrincipal = Annotated[Principal, Depends(get_principal)]
AccountPrincipal = Annotated[Principal, Depends(get_account_principal)]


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
        if principal.user is None or principal.role not in allowed:
            raise HTTPException(status.HTTP_403_FORBIDDEN, "Keine Berechtigung")
        return principal

    return _check


def require_password_mode() -> None:
    """Passwort-Anmeldung und -Verwaltung gibt es im OIDC-Betrieb nicht."""
    if settings.auth_mode != "password":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


UserPrincipal = Annotated[Principal, Depends(require_user)]
TenantPrincipal = Annotated[Principal, Depends(require_tenant)]
AdminPrincipal = Annotated[Principal, Depends(require_role(Role.ADMIN))]
ReviewerPrincipal = Annotated[Principal, Depends(require_role(Role.ADMIN, Role.REVIEWER))]
SuperadminPrincipal = Annotated[Principal, Depends(require_role())]
PasswordMode = Depends(require_password_mode)


__all__ = [
    "AccountPrincipal",
    "AdminPrincipal",
    "CSRF_HEADER",
    "CSRF_VALUE",
    "CurrentPrincipal",
    "DbSession",
    "PasswordMode",
    "Principal",
    "ReviewerPrincipal",
    "SuperadminPrincipal",
    "TenantPrincipal",
    "UserPrincipal",
    "api_error",
    "check_csrf",
    "get_principal",
    "memberships_of",
    "require_role",
    "resolve_tenant",
    "terms_accepted",
    "user_from_request",
]
