"""Mitglieder eines Mandanten und Einladungen."""
from __future__ import annotations

import secrets
from datetime import timedelta

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from .. import monitoring, ratelimit
from ..audit import audit_principal
from ..config import settings
from ..db import Invite, Membership, Role, Tenant, User, utcnow
from ..deps import AdminPrincipal, DbSession, UserPrincipal
from ..security import hash_token
from ..services.limits import enforce
from ..services.tenants import admin_count, get_membership, lock_tenant, revoke_sessions
from .serializers import invite_out, member_out

router = APIRouter(tags=["members"])

EMAIL_PATTERN = r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
ASSIGNABLE = (Role.ADMIN, Role.REVIEWER)


class RoleBody(BaseModel):
    role: Role


class InviteCreate(BaseModel):
    email: str = Field(pattern=EMAIL_PATTERN, max_length=254)
    role: Role = Role.REVIEWER


class InviteToken(BaseModel):
    token: str = Field(min_length=20, max_length=200)


def _aware(value):
    from datetime import timezone

    return value if value.tzinfo else value.replace(tzinfo=timezone.utc)


def invite_link(token: str) -> str:
    # Token im Fragment: geht nie an einen Server, in kein Log und keinen Referer
    return f"{settings.public_base}/einladung#{token}"


def create_invite(session: Session, tenant: Tenant, email: str, role: Role, created_by: int | None) -> tuple[Invite, str]:
    if role not in ASSIGNABLE:
        raise HTTPException(422, "Rolle muss Admin oder Prüfer sein")
    enforce(session, tenant, "max_pending_invites")
    token = secrets.token_urlsafe(32)
    invite = Invite(
        tenant_id=tenant.id,
        email=email.strip().lower(),
        role=role,
        token_hash=hash_token(token),
        created_by=created_by,
        expires_at=utcnow() + timedelta(days=settings.invite_days),
    )
    session.add(invite)
    session.commit()
    session.refresh(invite)
    return invite, invite_link(token)


# Mitglieder ------------------------------------------------------------------------------
@router.get("/members", summary="Mitglieder des Mandanten")
def list_members(principal: AdminPrincipal, session: DbSession) -> list[dict]:
    rows = session.exec(
        select(Membership, User)
        .where(Membership.tenant_id == principal.tenant_id, Membership.user_id == User.id)
        .order_by(User.email)
    ).all()
    return [member_out(m, u) for m, u in rows]


def _member(session: Session, tenant_id: int, user_id: int) -> Membership:
    membership = get_membership(session, tenant_id, user_id)
    if membership is None:
        raise HTTPException(404, "Mitglied nicht gefunden")
    return membership


def _protect_owner(tenant: Tenant | None, user_id: int, principal) -> None:
    """Die Inhaberin oder der Inhaber einer Sandbox kann nur selbst die Rolle abgeben oder gehen."""
    if tenant is not None and tenant.owner_user_id == user_id and principal.user_id != user_id:
        raise HTTPException(403, {"code": "owner_protected",
                                  "message": "Die Inhaberin oder der Inhaber der Sandbox kann nicht herabgestuft "
                                             "oder entfernt werden"})


@router.patch("/members/{user_id}", summary="Rolle eines Mitglieds ändern")
def change_role(user_id: int, body: RoleBody, principal: AdminPrincipal, session: DbSession) -> dict:
    if body.role not in ASSIGNABLE:
        raise HTTPException(422, "Rolle muss Admin oder Prüfer sein")
    tenant = lock_tenant(session, principal.tenant_id)  # bis zum Commit: Prüfen und Ändern in einem Zug
    membership = _member(session, principal.tenant_id, user_id)
    if membership.role == Role.ADMIN and body.role != Role.ADMIN:
        _protect_owner(tenant, user_id, principal)
        if admin_count(session, principal.tenant_id) <= 1:
            raise HTTPException(409, "Der letzte Admin kann nicht herabgestuft werden")
    changed = membership.role != body.role
    membership.role = body.role
    session.add(membership)
    if changed:
        revoke_sessions(session, user_id)  # neue Rolle gilt ab der nächsten Anmeldung, alte Sitzungen enden
    session.commit()
    audit_principal(session, principal, "member.role_changed", target_type="user", target_id=user_id,
                    details={"role": body.role.value})
    user = session.get(User, user_id)
    return member_out(membership, user)


@router.delete("/members/{user_id}", summary="Mitglied entfernen")
def remove_member(user_id: int, principal: AdminPrincipal, session: DbSession) -> dict:
    tenant = lock_tenant(session, principal.tenant_id)
    membership = _member(session, principal.tenant_id, user_id)
    _protect_owner(tenant, user_id, principal)
    if membership.role == Role.ADMIN and admin_count(session, principal.tenant_id) <= 1:
        raise HTTPException(409, "Der letzte Admin kann nicht entfernt werden")
    session.delete(membership)
    revoke_sessions(session, user_id)
    session.commit()
    audit_principal(session, principal, "member.removed", target_type="user", target_id=user_id)
    return {"ok": True}


# Einladungen -----------------------------------------------------------------------------
@router.get("/invites", summary="Einladungen des Mandanten")
def list_invites(principal: AdminPrincipal, session: DbSession) -> list[dict]:
    rows = session.exec(
        select(Invite).where(Invite.tenant_id == principal.tenant_id).order_by(Invite.id.desc())
    ).all()
    return [invite_out(i) for i in rows]


@router.post("/invites", status_code=201, summary="Einladung erzeugen; der Link wird nur einmal gezeigt")
def new_invite(body: InviteCreate, principal: AdminPrincipal, session: DbSession) -> dict:
    tenant = principal.tenant
    enforce(session, tenant, "max_members")
    invite, link = create_invite(session, tenant, body.email, body.role, principal.user_id)
    audit_principal(session, principal, "invite.created", target_type="invite", target_id=invite.id,
                    details={"role": body.role.value})
    return {**invite_out(invite), "link": link}


@router.delete("/invites/{invite_id}", summary="Einladung zurückziehen")
def revoke_invite(invite_id: int, principal: AdminPrincipal, session: DbSession) -> dict:
    invite = session.get(Invite, invite_id)
    if invite is None or invite.tenant_id != principal.tenant_id:
        raise HTTPException(404, "Einladung nicht gefunden")
    if invite.accepted_at is None and invite.revoked_at is None:
        invite.revoked_at = utcnow()
        session.add(invite)
        session.commit()
        audit_principal(session, principal, "invite.revoked", target_type="invite", target_id=invite.id)
    return invite_out(invite)


def _find_invite(session: Session, token: str) -> Invite:
    invite = session.exec(select(Invite).where(Invite.token_hash == hash_token(token))).first()
    if invite is None:
        raise HTTPException(404, {"code": "invite_invalid", "message": "Einladung nicht gefunden"})
    if invite.revoked_at is not None:
        raise HTTPException(410, {"code": "invite_revoked", "message": "Diese Einladung wurde zurückgezogen"})
    if invite.accepted_at is not None:
        raise HTTPException(410, {"code": "invite_used", "message": "Diese Einladung wurde schon angenommen"})
    if _aware(invite.expires_at) <= utcnow():
        raise HTTPException(410, {"code": "invite_expired", "message": "Diese Einladung ist abgelaufen"})
    return invite


def email_verified(user: User) -> bool:
    """Einladungen gelten für eine E-Mail-Adresse: Keycloak muss sie bestätigt haben.

    Passwort-Benutzer gibt es nur in der lokalen Entwicklung; ihre Adresse legt ein Admin fest.
    """
    return user.issuer is None or bool(user.email_verified)


def _invite_ratelimit(request: Request, principal: UserPrincipal) -> None:
    ratelimit.hit("invite", f"user:{principal.user_id}", 20)
    ratelimit.hit("invite-ip", ratelimit.client_ip(request), 60)


@router.post("/invites/lookup", summary="Einladung ansehen (angemeldet)")
def lookup_invite(body: InviteToken, principal: UserPrincipal, session: DbSession, request: Request) -> dict:
    _invite_ratelimit(request, principal)
    invite = _find_invite(session, body.token)
    tenant = session.get(Tenant, invite.tenant_id)
    return {
        "tenant_name": tenant.name if tenant else "",
        "role": invite.role,
        "expires_at": invite_out(invite)["expires_at"],
        "email_matches": principal.user.email.strip().lower() == invite.email,
        "email_verified": email_verified(principal.user),
        "already_member": get_membership(session, invite.tenant_id, principal.user_id) is not None,
    }


@router.post("/invites/accept", summary="Einladung annehmen")
def accept_invite(body: InviteToken, principal: UserPrincipal, session: DbSession, request: Request) -> dict:
    _invite_ratelimit(request, principal)
    user = principal.user
    invite = _find_invite(session, body.token)
    if user.email.strip().lower() != invite.email:
        raise HTTPException(403, {"code": "invite_email_mismatch",
                                  "message": "Die Einladung gilt für eine andere E-Mail-Adresse"})
    if not email_verified(user):
        raise HTTPException(403, {"code": "email_unverified",
                                  "message": "Bitte mit Google anmelden oder E-Mail-Adresse bestätigen"})
    tenant = session.get(Tenant, invite.tenant_id)
    if tenant is None or not tenant.active:
        raise HTTPException(410, {"code": "invite_invalid", "message": "Der Mandant ist nicht mehr aktiv"})
    if get_membership(session, tenant.id, user.id) is None:
        enforce(session, tenant, "max_members")
        session.add(Membership(tenant_id=tenant.id, user_id=user.id, role=invite.role))
    invite.accepted_at = utcnow()
    invite.accepted_by = user.id
    session.add(invite)
    session.commit()
    audit_principal(session, principal, "invite.accepted", tenant_id=tenant.id, target_type="invite",
                    target_id=invite.id, details={"role": invite.role.value})
    monitoring.emit("api", "auth", outcome="invite_accepted")
    return {"ok": True, "tenant": {"id": tenant.id, "slug": tenant.slug, "name": tenant.name}}


__all__ = ["create_invite", "invite_link", "router"]
