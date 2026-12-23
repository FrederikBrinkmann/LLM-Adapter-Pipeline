"""Anmeldung: Keycloak (OIDC) im Betrieb, Passwort nur für die lokale Entwicklung."""
from __future__ import annotations

import hashlib
import logging
from typing import Any, Optional

import jwt
from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import RedirectResponse
from pydantic import BaseModel
from sqlmodel import select

from .. import monitoring, oidc, ratelimit
from ..audit import audit
from ..config import settings
from ..db import Tenant, User, get_session, utcnow
from ..deps import (
    AccountPrincipal,
    DbSession,
    PasswordMode,
    UserPrincipal,
    check_csrf,
    memberships_of,
    resolve_tenant,
    terms_accepted,
)
from ..oidc import (
    OIDCError,
    check_state,
    exchange_code,
    get_provider,
    logout_url,
    safe_next,
    staff_allowlisted,
    start,
    verify_id_token,
)
from ..security import (
    create_access_token,
    create_state_token,
    decode_access_token,
    decode_state_token,
    hash_password,
    verify_password,
)
from ..services.tenants import ensure_sandbox, revoke_sessions
from .serializers import tenant_out, user_out

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/auth", tags=["auth"])

KEYCLOAK_ACCOUNT_PATH = "/account"
# Fehlercodes für die Anmeldeseite (?fehler=...), nie Eingaben von außen
ERROR_PAGES = {
    "terms_declined": "agb",
    "staff_denied": "kein-zugang",
    "inactive": "kein-zugang",
    "state_missing": "abgelaufen",
    "state_mismatch": "abgelaufen",
    "provider_unavailable": "nicht-verfuegbar",
    "google_denied": "google",
}


class LoginRequest(BaseModel):
    email: str
    password: str


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


class AcceptTerms(BaseModel):
    version: str


# Cookies ---------------------------------------------------------------------------------
def _state_path() -> str:
    return settings.cookie_path + "api/auth/oidc/"


def set_session_cookie(response: Response, token: str) -> None:
    response.set_cookie(
        settings.session_cookie_name, token, max_age=settings.access_token_minutes * 60,
        path=settings.cookie_path, secure=settings.secure_cookies, httponly=True, samesite="lax",
    )


def clear_session_cookie(response: Response) -> None:
    response.delete_cookie(settings.session_cookie_name, path=settings.cookie_path,
                           secure=settings.secure_cookies, httponly=True, samesite="lax")


def _redirect(path: str) -> RedirectResponse:
    response = RedirectResponse(settings.public_base + path, status_code=status.HTTP_303_SEE_OTHER)
    response.headers["Cache-Control"] = "no-store"
    return response


def _login_error(code: str) -> RedirectResponse:
    response = _redirect(f"/login?fehler={ERROR_PAGES.get(code, 'anmeldung')}")
    response.delete_cookie(settings.state_cookie_name, path=_state_path(), secure=settings.secure_cookies,
                           httponly=True, samesite="lax")
    return response


def _auth_ratelimit(request: Request) -> None:
    ratelimit.hit("auth", ratelimit.client_ip(request), settings.rate_limit_auth_per_minute)


# Öffentlich ------------------------------------------------------------------------------
@router.get("/config", summary="Anmeldeart und Links (öffentlich)")
def auth_config() -> dict:
    return {
        "mode": settings.auth_mode,
        "providers": ["kunden", "staff"] if settings.auth_mode == "oidc" else [],
        "google": settings.auth_mode == "oidc" and oidc.google_allowed(),
        "account_url": settings.oidc_kunden_issuer.rstrip("/") + KEYCLOAK_ACCOUNT_PATH,
        "terms_version": settings.terms_version,
    }


# Passwort (nur Entwicklung) ---------------------------------------------------------------
@router.post("/login", summary="Anmelden mit Passwort (nur LLM_PIPELINE_AUTH_MODE=password)",
             dependencies=[PasswordMode, Depends(_auth_ratelimit)])
def login(body: LoginRequest, session: DbSession, response: Response) -> dict:
    email = body.email.strip().lower()
    user = session.exec(select(User).where(User.email == email, User.issuer == None)).first()  # noqa: E711
    if user is None or not user.active or not user.password_hash or not verify_password(body.password, user.password_hash):
        audit(session, "auth.login_failed", details={"method": "password"})
        monitoring.emit("api", "auth", outcome="denied")
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "E-Mail oder Passwort falsch")
    user.last_login_at = utcnow()
    session.add(user)
    audit(session, "auth.login", user_id=user.id, actor=user.email, details={"method": "password"}, commit=False)
    session.commit()
    token = create_access_token(user.id, {"prv": "password", "sev": user.session_epoch or 0})
    set_session_cookie(response, token)
    monitoring.emit("api", "auth", outcome="login")
    return {"access_token": token, "token_type": "bearer", "user": user_out(user)}


@router.post("/password", summary="Eigenes Passwort ändern (nur Passwort-Modus)", dependencies=[PasswordMode])
def change_password(body: PasswordChange, principal: UserPrincipal, session: DbSession) -> dict:
    user = principal.user
    if not user.password_hash or not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Aktuelles Passwort ist falsch")
    if len(body.new_password) < 10:
        raise HTTPException(422, "Mindestens 10 Zeichen")
    user.password_hash = hash_password(body.new_password)
    session.add(user)
    audit(session, "auth.password_changed", user_id=user.id, actor=user.email, commit=False)
    session.commit()
    return {"ok": True}


# Sitzung ---------------------------------------------------------------------------------
def me_payload(session, principal) -> dict:
    user = principal.user
    accepted = terms_accepted(user)
    if user.is_superadmin:
        tenants = [{**tenant_out(t), "role": "superadmin"}
                   for t in session.exec(select(Tenant).order_by(Tenant.name)).all()]
    elif accepted:
        tenants = [{**tenant_out(t), "role": m.role.value} for m, t in memberships_of(session, user) if t.active]
    else:
        tenants = []
    role = principal.role.value if principal.role else None
    return {
        "user": {**user_out(user), "role": role},
        "tenants": tenants,
        "current_tenant": tenant_out(principal.tenant) if principal.tenant else None,
        "current_role": role,
        "terms": {"required": not accepted, "version": settings.terms_version,
                  "accepted_version": user.terms_version},
        "auth_mode": settings.auth_mode,
    }


@router.get("/me", summary="Angemeldeter Benutzer, Mandanten und Stand der Nutzungsbedingungen")
def me(principal: AccountPrincipal, session: DbSession) -> dict:
    return me_payload(session, principal)


@router.post("/accept-terms", summary="Nutzungsbedingungen in der aktuellen Fassung akzeptieren")
def accept_terms(body: AcceptTerms, principal: AccountPrincipal, session: DbSession, request: Request) -> dict:
    user = principal.user
    if body.version != settings.terms_version:
        raise HTTPException(status.HTTP_409_CONFLICT, {"code": "terms_outdated",
                                                       "message": "Die Nutzungsbedingungen wurden geändert. Bitte neu laden."})
    if user.terms_version != settings.terms_version:
        user.terms_version = settings.terms_version
        user.terms_accepted_at = utcnow()
        session.add(user)
        audit(session, "auth.terms_accepted", user_id=user.id, actor=user.email,
              details={"version": settings.terms_version}, commit=False)
        session.commit()
    ensure_sandbox(session, user)
    tenant, role = resolve_tenant(session, user, request.headers.get("x-tenant"), strict=False)
    principal.tenant, principal.membership_role = tenant, role
    return me_payload(session, principal)


def _end_sessions(claims: dict[str, Any]) -> None:
    """Abmelden beendet alle Sitzungen des Benutzers, auch kopierte oder ältere Cookies."""
    try:
        user_id = int(claims.get("sub", 0))
    except (TypeError, ValueError):
        return
    with get_session() as session:
        user = session.get(User, user_id)
        if user is None or int(claims.get("sev", 0) or 0) != (user.session_epoch or 0):
            return  # schon ungültig
        revoke_sessions(session, user_id)
        session.commit()


@router.post("/logout", summary="Abmelden; liefert die Adresse zum Abmelden bei Keycloak")
async def logout(request: Request, response: Response) -> dict:
    token = request.cookies.get(settings.session_cookie_name)
    claims: dict[str, Any] = {}
    if token:
        check_csrf(request)
        try:
            claims = decode_access_token(token)
        except jwt.PyJWTError:
            claims = {}
    if claims:
        await run_in_threadpool(_end_sessions, claims)
    clear_session_cookie(response)
    response.headers["Cache-Control"] = "no-store"
    if claims:
        monitoring.emit("api", "auth", outcome="logout")
    return {"redirect": await logout_url(claims.get("prv"), claims.get("idt"))}


# OIDC ------------------------------------------------------------------------------------
def _oidc_mode() -> None:
    if settings.auth_mode != "oidc":
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Not Found")


@router.get("/oidc/{provider}/start", summary="Anmeldung bei Keycloak beginnen",
            dependencies=[Depends(_oidc_mode), Depends(_auth_ratelimit)])
async def oidc_start(provider: str, next: Optional[str] = None, idp: Optional[str] = None) -> Response:
    try:
        result = await start(get_provider(provider), next, idp)
    except OIDCError as exc:
        logger.warning("OIDC-Start fehlgeschlagen: %s", exc.code)
        return _login_error(exc.code)
    response = RedirectResponse(result.url, status_code=status.HTTP_303_SEE_OTHER)
    response.headers["Cache-Control"] = "no-store"
    response.set_cookie(
        settings.state_cookie_name, create_state_token(result.state), max_age=settings.oidc_state_minutes * 60,
        path=_state_path(), secure=settings.secure_cookies, httponly=True, samesite="lax",
    )
    return response


def _display_name(claims: dict[str, Any]) -> str:
    name = claims.get("name") or " ".join(p for p in (claims.get("given_name"), claims.get("family_name")) if p)
    return str(name or "")[:120]


def blocked_identity(provider_name: str, claims: dict[str, Any]) -> str | None:
    """Nur Kunden-Realm: über Google (oder andere gesperrte Anbieter) verknüpfte Konten erhalten keinen Zugang.

    Keycloak liefert identity_provider (Anbieter dieser Anmeldung) und raum5_rollen (Realm-Rollen). Die Rolle
    google-konto hat jedes einmal mit Google verknüpfte Konto, auch wenn es sich später mit Passwort anmeldet.
    """
    if provider_name != "kunden":
        return None
    idp = str(claims.get("identity_provider") or "").strip().lower()
    blocked = {str(v).strip().lower() for v in settings.oidc_kunden_blocked_idps}
    roles = claims.get("raum5_rollen")
    roles = [str(r) for r in roles] if isinstance(roles, list) else []
    if idp and idp in blocked:
        return idp
    if settings.oidc_kunden_blocked_role and settings.oidc_kunden_blocked_role in roles:
        return settings.oidc_kunden_blocked_role
    return None


def _deny_blocked_identity(issuer: str, claims: dict[str, Any], reason: str) -> None:
    """Kein Benutzer, kein Mandant, keine Sitzung. Gibt es schon ein Konto, enden dessen Sitzungen."""
    with get_session() as session:
        user = session.exec(select(User).where(User.issuer == issuer, User.subject == claims["sub"])).first()
        if user is not None:
            revoke_sessions(session, user.id)
        sub_hash = hashlib.sha256(f"{issuer}|{claims['sub']}".encode()).hexdigest()[:16]
        audit(session, "login_denied", user_id=user.id if user else None, actor="oidc",
              details={"provider": "kunden", "reason": "google", "idp": reason, "subject_sha256": sub_hash})


def _upsert_user(provider_name: str, issuer: str, claims: dict[str, Any]) -> tuple[int | None, str, dict[str, Any]]:
    """Legt den Benutzer an oder aktualisiert ihn. Liefert (user_id, Ergebnis, Angaben fürs Sitzungs-Token)."""
    sub = claims["sub"]
    blocked = blocked_identity(provider_name, claims)
    if blocked:
        _deny_blocked_identity(issuer, claims, blocked)
        return None, "google_denied", {}
    # Nur die E-Mail-Adresse selbst, nie preferred_username (den kann man in Keycloak frei wählen)
    email = str(claims.get("email") or "").strip().lower()[:254]
    verified = claims.get("email_verified") is True and bool(email)
    username = str(claims.get("preferred_username") or "").strip().lower()[:254]
    with get_session() as session:
        user = session.exec(select(User).where(User.issuer == issuer, User.subject == sub)).first()
        if provider_name == "staff" and not staff_allowlisted(sub, username):
            if user is not None and user.is_superadmin:
                user.is_superadmin = False  # von der Allowlist entfernt
                session.add(user)
                revoke_sessions(session, user.id)
            audit(session, "auth.denied", details={"provider": "staff", "reason": "not_allowlisted"})
            return None, "staff_denied", {}
        created = user is None
        if created:
            user = User(issuer=issuer, subject=sub, email=email, name=_display_name(claims))
        elif not user.active:
            audit(session, "auth.denied", user_id=user.id, actor=user.email, details={"reason": "inactive"})
            return None, "inactive", {}
        if email:
            user.email = email
        user.email_verified = verified
        user.name = _display_name(claims) or user.name
        user.is_superadmin = provider_name == "staff"
        user.last_login_at = utcnow()
        session.add(user)
        session.commit()
        session.refresh(user)
        audit(session, "auth.signup" if created else "auth.login", user_id=user.id, actor=user.email,
              details={"method": "oidc", "provider": provider_name})
        ensure_sandbox(session, user)  # nur wenn die Nutzungsbedingungen schon akzeptiert sind
        extra = {"sev": user.session_epoch or 0, **({"usr": username} if provider_name == "staff" else {})}
        return user.id, "signup" if created and provider_name == "kunden" else "login", extra


@router.get("/oidc/{provider}/callback", summary="Rückkehr von Keycloak",
            dependencies=[Depends(_oidc_mode), Depends(_auth_ratelimit)])
async def oidc_callback(
    provider: str,
    request: Request,
    code: Optional[str] = None,
    state: Optional[str] = None,
    error: Optional[str] = None,
    error_description: Optional[str] = None,
) -> Response:
    try:
        prov = get_provider(provider)
        if error:
            # AGB bei Keycloak abgelehnt: eigene, freundliche Meldung. Sonst nichts von außen spiegeln.
            if error == "access_denied" and error_description == "termsAndConditionsDeclined":
                raise OIDCError("terms_declined")
            raise OIDCError("provider_error", "Keycloak meldet einen Fehler")
        raw = request.cookies.get(settings.state_cookie_name)
        if not raw:
            raise OIDCError("state_missing")
        try:
            stored = decode_state_token(raw)
        except jwt.PyJWTError as exc:
            raise OIDCError("state_missing", "state-Cookie ungültig oder abgelaufen") from exc
        check_state(stored, prov, state)
        if not code:
            raise OIDCError("code_missing")
        tokens = await exchange_code(prov, code, str(stored.get("verifier", "")))
        claims = await verify_id_token(prov, tokens["id_token"], str(stored.get("nonce", "")))
    except OIDCError as exc:
        logger.info("OIDC-Anmeldung abgelehnt: %s (%s)", exc.code, provider if provider in ("kunden", "staff") else "?")
        monitoring.emit("api", "auth", outcome="denied")
        return _login_error(exc.code)

    user_id, outcome, extra = await run_in_threadpool(_upsert_user, prov.name, prov.issuer, claims)
    if user_id is None:
        monitoring.emit("api", "auth", outcome="denied")
        return _login_error(outcome)
    monitoring.emit("api", "auth", outcome=outcome)
    response = _redirect(safe_next(stored.get("next")))
    response.delete_cookie(settings.state_cookie_name, path=_state_path(), secure=settings.secure_cookies,
                           httponly=True, samesite="lax")
    set_session_cookie(response, create_access_token(user_id, {**extra, "prv": prov.name, "idt": tokens["id_token"]}))
    return response
