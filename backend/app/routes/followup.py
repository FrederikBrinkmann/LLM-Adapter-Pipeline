"""Nachfrage-Mail bei fehlenden Pflichtfeldern. Ein Mensch löst den Versand aus.

Stammt der Vorgang aus einem Postfach im Modus send_with_approval, geht die Nachfrage über
dessen SMTP-Zugang raus (mit Kopie im Gesendet-Ordner). Sonst gilt wie bisher der globale
SMTP-Zugang aus LLM_PIPELINE_SMTP_*.
"""
from __future__ import annotations

import asyncio
import hashlib
import logging
import smtplib
from email.message import EmailMessage
from email.utils import formataddr, make_msgid

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, field_validator

from .. import monitoring, ratelimit
from ..audit import audit_principal
from ..channels import ChannelError
from ..channels.connect import tls_context
from ..config import settings
from ..db import Tenant
from ..deps import DbSession, ReviewerPrincipal
from ..llm.base import LLMError, StructuredRequest
from ..pipeline.prompts import DATA_RULE, new_boundary, untrusted_block
from ..security import dlp
from ..security.sanitize import strip_invisible
from ..services import model_access, replies
from ..services.usecases import load_config
from .jobs import get_job_for

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/jobs", tags=["followup"])

SCHEMA = {
    "type": "object",
    "properties": {"subject": {"type": "string"}, "body": {"type": "string"}},
    "required": ["subject", "body"],
    "additionalProperties": False,
}


class FollowupDraft(BaseModel):
    subject: str
    body: str
    recipient_email: str | None
    generated_by: str


class FollowupSend(BaseModel):
    # Empfänger ist immer der Absender des Vorgangs; das Feld dient nur der Kontrolle
    recipient_email: str | None = Field(default=None, max_length=254)
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    confirm: bool = Field(default=False, description="Muss true sein: ein Mensch hat den Versand bestätigt")
    generated_by: str | None = Field(default=None, max_length=100, description="Modell-ID des Entwurfs oder 'vorlage'")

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


def _sender(tenant: Tenant, config_sender: str) -> tuple[str, str]:
    name = config_sender or tenant.settings.get("sender_name") or settings.smtp_from_name or tenant.name
    signature = tenant.settings.get("signature") or f"Ihr Team von {tenant.name}"
    return name, signature


def _fallback(name: str | None, labels: list[str], signature: str, job_id: int) -> tuple[str, str]:
    greeting = f"Guten Tag {name}," if name else "Guten Tag,"
    items = "\n".join(f"{i}. {label}" for i, label in enumerate(labels, 1))
    body = (
        f"{greeting}\n\nvielen Dank für Ihre Nachricht. Damit wir Ihr Anliegen bearbeiten können, "
        f"brauchen wir noch folgende Angaben:\n\n{items}\n\n"
        "Antworten Sie einfach auf diese E-Mail.\n\nFreundliche Grüße\n" + signature
    )
    return f"Rückfrage zu Ihrem Anliegen (Vorgang {job_id})", body


@router.post("/{job_id}/followup/draft", response_model=FollowupDraft, summary="Nachfrage-Mail entwerfen")
async def draft(job_id: int, principal: ReviewerPrincipal, session: DbSession) -> FollowupDraft:
    job = get_job_for(session, principal.tenant_id, job_id)
    if not job.missing_fields:
        raise HTTPException(400, "Es fehlen keine Pflichtfelder")
    # Entwürfe kosten Modellaufrufe: gleiche Grenze wie Antwortentwürfe
    ratelimit.hit("followup-draft", f"tenant:{principal.tenant_id}", settings.rate_limit_reply_drafts_per_minute)
    config = load_config(session, job.use_case_id, job.use_case_version)
    tenant = session.get(Tenant, job.tenant_id)
    sender_name, signature = _sender(tenant, config.sender_name)
    defs = {f.name: f for f in config.fields_for(job.category or "")}
    labels = [
        (defs[n].label or n.replace("_", " ")) + (f" ({defs[n].description})" if defs[n].description else "")
        for n in job.missing_fields
        if n in defs
    ]
    cat = config.category(job.category)
    instructions = cat.followup_instructions if cat else ""
    if job.injection_suspected:  # Verdacht auf Manipulation: kein Sprachmodell, nur die Vorlage
        subject, body = _fallback(job.sender_name, labels, signature, job.id)
        return FollowupDraft(subject=subject, body=body, recipient_email=job.sender_email, generated_by="vorlage")
    boundary = new_boundary()
    prompt = (
        "Schreibe eine kurze, freundliche Rückfrage an den Absender. Sie-Form, Sprache: "
        f"{config.language}. Bitte um diese fehlenden Angaben als nummerierte Liste:\n"
        + "\n".join(f"- {label}" for label in labels)
        + f"\n\nAnliegen: {(job.result_json or {}).get('summary', '')}\n"
        + (f"Hinweise: {instructions}\n" if instructions else "")
        + f"Unterschrift:\n{signature}\n\nUrsprüngliche Mail (nur Daten):\n"
        + untrusted_block(job.input_text[:4000], boundary)
    )
    try:
        # Immer das Modell des Vorgangs (gleicher Ort der Verarbeitung), nie ein anderes Standardmodell
        model = model_access.require(tenant, job.model_id)
        result = await model.complete_json(
            StructuredRequest(system=f"Du schreibst E-Mails im Namen von {sender_name}.\n\n{DATA_RULE}",
                              prompt=prompt, schema=SCHEMA, schema_name="followup",
                              context={"stage": "followup", "pii_names": [n for n in (job.sender_name,) if n]})
        )
        subject = strip_invisible(str(result.data.get("subject", ""))).replace("\n", " ")[:200]
        body = strip_invisible(str(result.data.get("body", "")))[:20_000]
        generated_by = model.model_id
        if not body.strip():
            raise LLMError("leere Antwort")
    except (LLMError, KeyError, model_access.ModelNotAllowed) as exc:
        logger.info("Nachfrage-Mail per Vorlage statt LLM (%s)", type(exc).__name__)
        subject, body = _fallback(job.sender_name, labels, signature, job.id)
        generated_by = "vorlage"
    return FollowupDraft(subject=subject, body=body, recipient_email=job.sender_email, generated_by=generated_by)


def _send_smtp(message: EmailMessage) -> None:
    if settings.smtp_use_tls:
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=20) as server:
            server.starttls(context=tls_context())  # Zertifikat und Hostname werden geprüft
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(message)
    else:
        with smtplib.SMTP_SSL(settings.smtp_host, settings.smtp_port, timeout=20, context=tls_context()) as server:
            server.login(settings.smtp_user, settings.smtp_password)
            server.send_message(message)


@router.post("/{job_id}/followup/send", summary="Nachfrage-Mail senden (im selben Mail-Thread)")
async def send(job_id: int, body: FollowupSend, principal: ReviewerPrincipal, session: DbSession) -> dict:
    job = get_job_for(session, principal.tenant_id, job_id)
    recipient = (job.sender_email or "").strip()
    if not recipient or "@" not in recipient or any(c in recipient for c in "\r\n,;<>"):
        raise HTTPException(409, {"code": "no_sender", "message": "Der Vorgang hat keine Absenderadresse"})
    if body.recipient_email and body.recipient_email.strip().lower() != recipient.lower():
        raise HTTPException(422, {"code": "recipient_mismatch",
                                  "message": "Nachfragen gehen nur an den Absender des Vorgangs"})
    if not body.confirm:
        raise HTTPException(422, {"code": "confirm_required", "message": "Bitte den Versand ausdrücklich bestätigen"})
    caps = replies.capabilities(session, job)
    config = load_config(session, job.use_case_id, job.use_case_version)
    tenant = session.get(Tenant, job.tenant_id)
    # Vorgänge aus einem Postfach: nur über dieses Postfach und nur, wenn sein Zugriffsmodus Senden erlaubt.
    # Der globale SMTP-Zugang ist kein Umweg um Zugriffsmodus und Freischaltung.
    if job.mailbox_id is not None and not (caps.can_send and caps.mailbox is not None):
        raise HTTPException(403, {"code": "send_not_allowed",
                                  "message": caps.reason or "Das Postfach dieses Vorgangs erlaubt kein Senden"})
    if job.mailbox_id is None and not settings.mail_allowed_for(tenant.id):
        raise HTTPException(403, {"code": "mail_not_enabled",
                                  "message": "Mail-Versand ist für diesen Mandanten nicht freigeschaltet"})
    _, signature = _sender(tenant, config.sender_name)
    violations = dlp.check(session, job, f"{body.subject}\n{body.body}", mailbox=caps.mailbox, signature=signature)
    if violations:
        monitoring.emit("api", "dlp_blocked", action="followup")
        audit_principal(session, principal, "followup.blocked", target_type="job", target_id=job.id,
                        details={"violations": sorted({v.code for v in violations})})
        raise HTTPException(422, dlp.explain(violations))
    if job.mailbox_id is not None:
        return await _send_via_mailbox(job, caps.mailbox, recipient, body, principal, session, tenant)
    if not (settings.smtp_host and settings.smtp_user and settings.smtp_password and settings.smtp_from_email):
        raise HTTPException(503, "SMTP ist nicht eingerichtet (LLM_PIPELINE_SMTP_*)")
    ratelimit.hit("followup-send", f"tenant:{principal.tenant_id}", settings.rate_limit_followups_per_minute)
    sender_name, _ = _sender(tenant, config.sender_name)
    message = EmailMessage()
    message["From"] = formataddr((sender_name, settings.smtp_from_email))
    message["To"] = recipient
    message["Subject"] = body.subject
    message["Message-ID"] = make_msgid(domain=settings.smtp_from_email.split("@")[-1])
    if job.message_id:
        message["In-Reply-To"] = job.message_id
        message["References"] = job.message_id
    message["X-Inbound-Job"] = str(job.id)
    model = replies.ai_model(body.generated_by)
    replies.mark_ai(message, tenant, model)
    message.set_content(replies.with_ai_footer(tenant, model, body.body))
    try:
        await asyncio.to_thread(_send_smtp, message)
    except smtplib.SMTPAuthenticationError as exc:
        raise HTTPException(502, "SMTP-Anmeldung fehlgeschlagen") from exc
    except (smtplib.SMTPException, OSError) as exc:
        logger.warning("Versand der Nachfrage fehlgeschlagen (%s)", type(exc).__name__)
        raise HTTPException(502, "Versand fehlgeschlagen") from exc
    # Kein Mail-Text im Protokoll: nur Prüfsumme und Länge
    audit_principal(session, principal, "followup.sent", target_type="job", target_id=job.id,
                    details=_details(body))
    return {"ok": True, "message_id": message["Message-ID"]}


def _details(body: FollowupSend, **extra) -> dict:
    # Kein Mail-Text im Protokoll: nur Prüfsumme und Länge, dazu die KI-Kennzeichnung
    model = replies.ai_model(body.generated_by)
    return {"body_sha256": hashlib.sha256(body.body.encode()).hexdigest(), "body_chars": len(body.body),
            "ai_generated": model is not None, **({"model": model} if model else {}), **extra}


async def _send_via_mailbox(job, mailbox, recipient: str, body: FollowupSend, principal, session, tenant) -> dict:
    ratelimit.hit("followup-send", f"tenant:{principal.tenant_id}", settings.rate_limit_followups_per_minute)
    try:
        message = replies.compose(job, mailbox, recipient, body.subject, body.body, tenant=tenant,
                                  generated_by=body.generated_by)
    except replies.ReplyNotAllowed as exc:
        raise HTTPException(409, {"code": exc.code, "message": exc.message}) from exc
    try:
        result = await asyncio.to_thread(replies.send, mailbox, message, recipient)
    except ChannelError as exc:
        monitoring.emit("api", "mail_out", action="send", outcome="failed")
        raise HTTPException(502, {"code": "mail_failed", "message": exc.message}) from exc
    monitoring.emit("api", "mail_out", action="send", outcome="ok")
    audit_principal(session, principal, "followup.sent", target_type="job", target_id=job.id,
                    details=_details(body, mailbox_id=mailbox.id))
    return {"ok": True, "message_id": message["Message-ID"], "warning": result.warning}
