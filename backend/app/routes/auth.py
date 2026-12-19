from __future__ import annotations

from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel
from sqlmodel import select

from ..audit import audit
from ..db import Role, Tenant, User, utcnow
from ..deps import DbSession, UserPrincipal
from ..security import create_access_token, hash_password, verify_password
from .serializers import tenant_out, user_out

router = APIRouter(prefix="/auth", tags=["auth"])


class LoginRequest(BaseModel):
    email: str
    password: str


class PasswordChange(BaseModel):
    current_password: str
    new_password: str


@router.post("/login", summary="Anmelden")
def login(body: LoginRequest, session: DbSession) -> dict:
    user = session.exec(select(User).where(User.email == body.email.strip().lower())).first()
    if user is None or not user.active or not verify_password(body.password, user.password_hash):
        audit(session, "auth.login_failed", details={"email": body.email.strip().lower()[:120]})
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, "E-Mail oder Passwort falsch")
    user.last_login_at = utcnow()
    session.add(user)
    audit(session, "auth.login", tenant_id=user.tenant_id, user_id=user.id, actor=user.email, commit=False)
    session.commit()
    return {"access_token": create_access_token(user.id), "token_type": "bearer", "user": user_out(user)}


@router.get("/me", summary="Angemeldeter Benutzer und verfügbare Mandanten")
def me(principal: UserPrincipal, session: DbSession) -> dict:
    user = principal.user
    if user.role == Role.SUPERADMIN:
        tenants = session.exec(select(Tenant).order_by(Tenant.name)).all()
    else:
        tenants = [t for t in [session.get(Tenant, user.tenant_id)] if t]
    return {
        "user": user_out(user),
        "tenants": [tenant_out(t) for t in tenants],
        "current_tenant": tenant_out(principal.tenant) if principal.tenant else None,
    }


@router.post("/password", summary="Eigenes Passwort ändern")
def change_password(body: PasswordChange, principal: UserPrincipal, session: DbSession) -> dict:
    user = principal.user
    if not verify_password(body.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, "Aktuelles Passwort ist falsch")
    if len(body.new_password) < 10:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "Mindestens 10 Zeichen")
    user.password_hash = hash_password(body.new_password)
    session.add(user)
    audit(session, "auth.password_changed", tenant_id=user.tenant_id, user_id=user.id, actor=user.email, commit=False)
    session.commit()
    return {"ok": True}
