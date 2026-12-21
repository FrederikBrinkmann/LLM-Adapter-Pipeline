from __future__ import annotations

import asyncio
import imaplib
import ssl
from typing import Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import select

from ..audit import audit_principal
from ..db import Mailbox
from ..deps import AdminPrincipal, DbSession
from ..net_guard import BlockedTarget, check_hostname, check_imap_host
from ..security import decrypt_secret, encrypt_secret
from ..services.limits import enforce
from ..services.usecases import get_use_case
from .serializers import mailbox_out

router = APIRouter(prefix="/mailboxes", tags=["mailboxes"])


class MailboxCreate(BaseModel):
    name: str = Field(min_length=2)
    imap_host: str = Field(max_length=253)
    imap_port: int = Field(default=993, ge=1, le=65535)
    username: str
    password: str
    folder: str = "INBOX"
    use_case_id: int
    model_id: Optional[str] = None
    active: bool = True
    poll_interval_seconds: int = Field(default=60, ge=15, le=3600)


class MailboxUpdate(BaseModel):
    name: Optional[str] = None
    imap_host: Optional[str] = Field(default=None, max_length=253)
    imap_port: Optional[int] = Field(default=None, ge=1, le=65535)
    username: Optional[str] = None
    password: Optional[str] = None
    folder: Optional[str] = None
    use_case_id: Optional[int] = None
    model_id: Optional[str] = None
    active: Optional[bool] = None
    poll_interval_seconds: Optional[int] = Field(default=None, ge=15, le=3600)


def _get(session, tenant_id: int, mailbox_id: int) -> Mailbox:
    mailbox = session.get(Mailbox, mailbox_id)
    if mailbox is None or mailbox.tenant_id != tenant_id:
        raise HTTPException(404, "Postfach nicht gefunden")
    return mailbox


@router.get("")
def list_mailboxes(principal: AdminPrincipal, session: DbSession) -> list[dict]:
    rows = session.exec(select(Mailbox).where(Mailbox.tenant_id == principal.tenant_id).order_by(Mailbox.name))
    return [mailbox_out(m) for m in rows.all()]


def _host(value: str) -> str:
    try:
        return check_hostname(value)
    except BlockedTarget as exc:
        raise HTTPException(422, {"code": "blocked_target", "message": "IMAP-Server: nur ein Hostname, z. B. imap.example.org"}) from exc


@router.post("", status_code=201)
def create_mailbox(body: MailboxCreate, principal: AdminPrincipal, session: DbSession) -> dict:
    enforce(session, principal.tenant, "max_mailboxes")
    get_use_case(session, principal.tenant_id, body.use_case_id)
    body.imap_host = _host(body.imap_host)
    data = body.model_dump(exclude={"password"})
    mailbox = Mailbox(tenant_id=principal.tenant_id, password_encrypted=encrypt_secret(body.password), **data)
    session.add(mailbox)
    session.commit()
    session.refresh(mailbox)
    audit_principal(session, principal, "mailbox.created", target_type="mailbox", target_id=mailbox.id,
                    details={"name": mailbox.name, "host": mailbox.imap_host})
    return mailbox_out(mailbox)


@router.patch("/{mailbox_id}")
def update_mailbox(mailbox_id: int, body: MailboxUpdate, principal: AdminPrincipal, session: DbSession) -> dict:
    mailbox = _get(session, principal.tenant_id, mailbox_id)
    data = body.model_dump(exclude_none=True)
    if "use_case_id" in data:
        get_use_case(session, principal.tenant_id, data["use_case_id"])
    if "imap_host" in data:
        data["imap_host"] = _host(data["imap_host"])
    if "password" in data:
        mailbox.password_encrypted = encrypt_secret(data.pop("password"))
    for key, value in data.items():
        setattr(mailbox, key, value)
    session.add(mailbox)
    session.commit()
    audit_principal(session, principal, "mailbox.updated", target_type="mailbox", target_id=mailbox.id,
                    details={"fields": sorted(body.model_dump(exclude_none=True))})
    return mailbox_out(mailbox)


def _check_imap(host: str, port: int, user: str, password: str, folder: str) -> dict:
    try:
        check_imap_host(host, port)
    except BlockedTarget as exc:
        return {"ok": False, "error": str(exc)}
    try:
        with imaplib.IMAP4_SSL(host, port, ssl_context=ssl.create_default_context(), timeout=15) as imap:
            imap.login(user, password)
            status, data = imap.select(folder, readonly=True)
            if status != "OK":
                return {"ok": False, "error": f"Ordner '{folder}' nicht gefunden"}
            return {"ok": True, "messages": int(data[0]) if data and data[0] else 0}
    except imaplib.IMAP4.error:
        return {"ok": False, "error": "Anmeldung am IMAP-Server fehlgeschlagen"}
    except OSError as exc:
        return {"ok": False, "error": f"IMAP-Server nicht erreichbar ({exc.__class__.__name__})"}


@router.post("/{mailbox_id}/test", summary="IMAP-Anmeldung prüfen")
async def test_mailbox(mailbox_id: int, principal: AdminPrincipal, session: DbSession) -> dict:
    mailbox = _get(session, principal.tenant_id, mailbox_id)
    password = decrypt_secret(mailbox.password_encrypted) or ""
    return await asyncio.to_thread(
        _check_imap, mailbox.imap_host, mailbox.imap_port, mailbox.username, password, mailbox.folder
    )
