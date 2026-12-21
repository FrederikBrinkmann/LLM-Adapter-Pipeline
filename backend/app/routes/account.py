"""Eigenes Konto: Überblick und Löschen („Konto und Daten löschen“)."""
from __future__ import annotations

from fastapi import APIRouter, HTTPException, Response
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel

from .. import monitoring
from ..audit import audit
from ..config import settings
from ..db import Role
from ..deps import AccountPrincipal, DbSession, memberships_of
from ..oidc import logout_url
from ..services.tenants import admin_count, clear_demo_records, delete_account
from .auth import KEYCLOAK_ACCOUNT_PATH, clear_session_cookie
from .serializers import user_out

router = APIRouter(prefix="/account", tags=["account"])
CONFIRM_WORD = "LÖSCHEN"


class DeleteBody(BaseModel):
    confirm: str


def _overview(session, user) -> dict:
    tenants = []
    for membership, tenant in memberships_of(session, user):
        deleted = (tenant.is_sandbox and membership.role == Role.ADMIN and admin_count(session, tenant.id) == 1)
        tenants.append({"id": tenant.id, "name": tenant.name, "slug": tenant.slug, "role": membership.role,
                        "is_sandbox": tenant.is_sandbox, "deleted_with_account": deleted})
    return {
        "user": user_out(user),
        "tenants": tenants,
        "keycloak_account_url": settings.oidc_kunden_issuer.rstrip("/") + KEYCLOAK_ACCOUNT_PATH,
        "confirm_word": CONFIRM_WORD,
    }


@router.get("", summary="Eigenes Konto und was beim Löschen wegfällt")
def account(principal: AccountPrincipal, session: DbSession) -> dict:
    return _overview(session, principal.user)


@router.delete("", summary="Konto und Daten löschen")
async def delete(body: DeleteBody, principal: AccountPrincipal, response: Response) -> dict:
    if body.confirm.strip().upper() != CONFIRM_WORD:
        raise HTTPException(422, f"Zum Bestätigen „{CONFIRM_WORD}“ eingeben")
    user = principal.user
    provider = "staff" if user.is_superadmin and user.issuer else ("kunden" if user.issuer else None)

    def _run() -> list[str]:
        from ..db import get_session

        with get_session() as session:
            fresh = session.get(type(user), user.id)
            namespaces = delete_account(session, fresh)
            audit(session, "account.deleted", details={"sandboxes_deleted": len(namespaces)})
        clear_demo_records(namespaces)
        return namespaces

    await run_in_threadpool(_run)
    clear_session_cookie(response)
    monitoring.emit("api", "auth", outcome="logout")
    return {"ok": True, "redirect": await logout_url(provider, None)}
