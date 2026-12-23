"""Antwort auf eine eingegangene Mail: entwerfen, bearbeiten, als Entwurf ablegen oder senden.

Was erlaubt ist, bestimmt der Zugriffsmodus des Postfachs, aus dem der Vorgang stammt:
read_only nur entwerfen (zum Kopieren), drafts zusätzlich im Entwurfsordner ablegen,
send_with_approval zusätzlich senden. Senden verlangt eine ausdrückliche Bestätigung.
"""
from __future__ import annotations

import asyncio
import hashlib

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from .. import monitoring, ratelimit
from ..audit import audit_principal
from ..channels import ChannelError
from ..config import settings
from ..db import Tenant
from ..deps import DbSession, ReviewerPrincipal
from ..security import dlp
from ..security.sanitize import strip_invisible
from ..services import replies
from ..services.usecases import load_config
from .jobs import get_job_for

router = APIRouter(prefix="/jobs", tags=["replies"])


class ReplyIn(BaseModel):
    # Empfänger ist immer der Absender des Vorgangs; das Feld dient nur der Kontrolle
    recipient_email: str | None = Field(default=None, max_length=254)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    # Woher der Entwurf stammt (Modell-ID oder "vorlage"); für die KI-Kennzeichnung beim Versand
    generated_by: str | None = Field(default=None, max_length=100)

    @field_validator("subject")
    @classmethod
    def _one_line(cls, value: str) -> str:
        if any(c in value for c in "\r\n\x00"):
            raise ValueError("Der Betreff muss eine Zeile sein")
        return strip_invisible(value)

    @field_validator("body")
    @classmethod
    def _visible(cls, value: str) -> str:
        return strip_invisible(value)  # was Prüfer nicht sehen, geht nicht hinaus


class ReplySend(ReplyIn):
    confirm: bool = Field(default=False, description="Muss true sein: ein Mensch hat den Versand bestätigt")


def _forbidden(exc: replies.ReplyNotAllowed) -> HTTPException:
    status = 409 if exc.code in ("no_sender", "no_mailbox", "no_from") else 403
    return HTTPException(status, {"code": exc.code, "message": exc.message})


def _check_recipient(body: ReplyIn, recipient: str | None) -> None:
    if body.recipient_email and recipient and body.recipient_email.strip().lower() != recipient.lower():
        raise HTTPException(422, {"code": "recipient_mismatch", "message": "Antworten gehen nur an den Absender des Vorgangs"})


def check_outgoing(session, principal, job, mailbox, text: str, action: str) -> None:
    """Datenabfluss-Prüfung: blockiert mit Erklärung, der Mensch kann den Text ändern."""
    tenant = session.get(Tenant, job.tenant_id)
    config = load_config(session, job.use_case_id, job.use_case_version)
    _, signature = replies.sender_identity(tenant, config, mailbox)
    violations = dlp.check(session, job, text, mailbox=mailbox, signature=signature)
    if violations:
        monitoring.emit("api", "dlp_blocked", action=action)
        audit_principal(session, principal, "reply.blocked", target_type="job", target_id=job.id,
                        details={"action": action, "violations": sorted({v.code for v in violations})})
        raise HTTPException(422, dlp.explain(violations))


def _audit_details(mailbox_id: int, body: str, generated_by: str | None = None, **extra) -> dict:
    # Kein Mail-Text, kein Betreff, kein Empfänger im Protokoll: nur Prüfsumme und Länge
    model = replies.ai_model(generated_by)
    return {"mailbox_id": mailbox_id, "body_sha256": hashlib.sha256(body.encode()).hexdigest(),
            "body_chars": len(body), "ai_generated": model is not None, **({"model": model} if model else {}),
            **extra}


@router.get("/{job_id}/reply", summary="Was mit einer Antwort auf diesen Vorgang möglich ist")
def reply_options(job_id: int, principal: ReviewerPrincipal, session: DbSession) -> dict:
    job = get_job_for(session, principal.tenant_id, job_id)
    caps = replies.capabilities(session, job)
    mailbox = caps.mailbox
    return {
        "mailbox": None if mailbox is None else {"id": mailbox.id, "name": mailbox.name, "protocol": mailbox.protocol,
                                                 "access_mode": mailbox.access_mode},
        "recipient_email": caps.recipient,
        "can_draft": mailbox is not None,
        "can_save_draft": caps.can_save_draft,
        "can_send": caps.can_send,
        "reason": caps.reason,
    }


@router.post("/{job_id}/reply/draft", response_model=replies.ReplyDraft, summary="Antwort entwerfen (Sprachmodell)")
async def draft_reply(job_id: int, principal: ReviewerPrincipal, session: DbSession) -> replies.ReplyDraft:
    job = get_job_for(session, principal.tenant_id, job_id)
    caps = replies.capabilities(session, job)
    if caps.mailbox is None:
        raise _forbidden(replies.ReplyNotAllowed("no_mailbox", "Der Vorgang stammt aus keinem Postfach"))
    ratelimit.hit("reply-draft", f"tenant:{principal.tenant_id}", settings.rate_limit_reply_drafts_per_minute)
    config = load_config(session, job.use_case_id, job.use_case_version)
    return await replies.draft(session, job, config, caps.mailbox)


@router.post("/{job_id}/reply/save-draft", summary="Antwort als Entwurf ins Postfach legen")
async def save_draft(job_id: int, body: ReplyIn, principal: ReviewerPrincipal, session: DbSession) -> dict:
    job = get_job_for(session, principal.tenant_id, job_id)
    caps = replies.capabilities(session, job)
    try:
        mailbox = replies.require(caps, "draft")
        _check_recipient(body, caps.recipient)
        ratelimit.hit("reply", f"tenant:{principal.tenant_id}", settings.rate_limit_replies_per_minute)
        # Ein Entwurf darf auch ohne Absenderadresse entstehen; dann bleibt To leer
        message = replies.compose(job, mailbox, caps.recipient or "", body.subject, body.body,
                                  tenant=session.get(Tenant, job.tenant_id), generated_by=body.generated_by)
    except replies.ReplyNotAllowed as exc:
        raise _forbidden(exc) from exc
    check_outgoing(session, principal, job, mailbox, f"{body.subject}\n{body.body}", "draft")
    try:
        folder = await asyncio.to_thread(replies.save_draft, mailbox, message)
    except ChannelError as exc:
        monitoring.emit("api", "mail_out", action="draft", outcome="failed")
        raise HTTPException(502, {"code": "mail_failed", "message": exc.message}) from exc
    monitoring.emit("api", "mail_out", action="draft", outcome="ok")
    audit_principal(session, principal, "reply.draft_saved", target_type="job", target_id=job.id,
                    details=_audit_details(mailbox.id, body.body, body.generated_by, folder=folder))
    return {"ok": True, "folder": folder, "message_id": message["Message-ID"]}


@router.post("/{job_id}/reply/send", summary="Antwort senden (nach ausdrücklicher Bestätigung)")
async def send_reply(job_id: int, body: ReplySend, principal: ReviewerPrincipal, session: DbSession) -> dict:
    job = get_job_for(session, principal.tenant_id, job_id)
    caps = replies.capabilities(session, job)
    try:
        mailbox = replies.require(caps, "send")
        _check_recipient(body, caps.recipient)
        if not body.confirm:
            raise HTTPException(422, {"code": "confirm_required", "message": "Bitte den Versand ausdrücklich bestätigen"})
        ratelimit.hit("reply", f"tenant:{principal.tenant_id}", settings.rate_limit_replies_per_minute)
        message = replies.compose(job, mailbox, caps.recipient, body.subject, body.body,
                                  tenant=session.get(Tenant, job.tenant_id), generated_by=body.generated_by)
    except replies.ReplyNotAllowed as exc:
        raise _forbidden(exc) from exc
    check_outgoing(session, principal, job, mailbox, f"{body.subject}\n{body.body}", "send")
    try:
        result = await asyncio.to_thread(replies.send, mailbox, message, caps.recipient)
    except ChannelError as exc:
        monitoring.emit("api", "mail_out", action="send", outcome="failed")
        raise HTTPException(502, {"code": "mail_failed", "message": exc.message}) from exc
    monitoring.emit("api", "mail_out", action="send", outcome="ok")
    audit_principal(session, principal, "reply.sent", target_type="job", target_id=job.id,
                    details=_audit_details(mailbox.id, body.body, body.generated_by,
                                           sent_copy=bool(result.sent_copy_folder)))
    return {"ok": True, "message_id": message["Message-ID"], "sent_copy_folder": result.sent_copy_folder,
            "warning": result.warning}
