"""Prüf-Warteschlange: unsichere Vorgänge bestätigen, korrigieren, freigeben oder ablehnen."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import select

from ..audit import audit_principal
from ..config import settings
from ..connectors import templates as catalog
from ..db import Connector, Correction, Job, JobStatus, Membership, Tenant, UseCase, utcnow
from ..deps import DbSession, ReviewerPrincipal
from ..llm.base import LLMError
from ..pipeline.analyze import analyze
from ..security import risk
from ..services.jobs import (
    apply_security,
    config_connector_ids,
    email_input,
    reevaluate,
    schedule_deliveries,
    store_reviewed,
)
from ..services import model_access
from ..services.usecases import load_config
from .jobs import audit_staff_read, deliveries_for, get_job_for
from .serializers import job_detail, job_summary

router = APIRouter(prefix="/review", tags=["review"])

OPEN = (JobStatus.NEEDS_REVIEW,)


class ReviewUpdate(BaseModel):
    fields: dict[str, Any] = Field(default_factory=dict, description="Korrigierte Werte je Feld")
    summary: Optional[str] = None


class Reclassify(BaseModel):
    category: str


class RejectBody(BaseModel):
    reason: str = ""


class ApproveBody(BaseModel):
    confirm_risk: bool = Field(default=False, description="Bei Verdacht auf Manipulation: Mensch hat die Warnung gelesen")
    bank_verified: bool = Field(default=False, description="Bankverbindung über einen zweiten Kanal bestätigt")
    verification_note: str = Field(default="", max_length=300,
                                   description="Wie und mit wem die Bankverbindung bestätigt wurde")


FOUR_EYES_MESSAGE = ("Vier-Augen-Prinzip: Erste Freigabe gespeichert. Eine zweite Person des Mandanten muss "
                     "den Vorgang ebenfalls freigeben.")


def _four_eyes(session, job: Job, connector_ids: list[int] | None = None) -> bool:
    """Hochrisiko (Bankverbindung, Zahlung, Löschung) und im Anwendungsfall eingeschaltet (Standard).
    Geht der Vorgang an ein Buchhaltungssystem (Vorlage mit four_eyes), immer: ohne Ausnahme für Sandboxen
    und unabhängig von der Einstellung im Anwendungsfall."""
    if not ((job.security or {}).get("policy") or {}).get("risk"):
        return False
    for cid in connector_ids or []:
        connector = session.get(Connector, cid)
        template = catalog.template_of(connector) if connector and connector.tenant_id == job.tenant_id else None
        if template is not None and template.four_eyes:
            return True
    if not load_config(session, job.use_case_id, job.use_case_version).four_eyes:
        return False
    tenant = session.get(Tenant, job.tenant_id)
    return not (tenant and tenant.is_sandbox and settings.four_eyes_sandbox_exception)


def _single_member_hint(session, tenant_id: int) -> str:
    members = session.exec(select(Membership).where(Membership.tenant_id == tenant_id)).all()
    if len(members) > 1:
        return ""
    return " In diesem Mandanten gibt es nur eine Person: bitte unter „Mitglieder“ eine zweite Person einladen."


def _open_job(session, principal, job_id: int) -> Job:
    job = get_job_for(session, principal.tenant_id, job_id)
    if job.status not in OPEN:
        raise HTTPException(409, "Vorgang ist nicht in der Prüfung")
    return job


@router.get("")
def queue(principal: ReviewerPrincipal, session: DbSession, use_case_id: Optional[int] = None) -> list[dict]:
    query = select(Job).where(Job.tenant_id == principal.tenant_id, Job.status.in_(OPEN))
    if use_case_id:
        query = query.where(Job.use_case_id == use_case_id)
    rows = session.exec(query.order_by(Job.created_at)).all()
    order = {"urgent": 0, "high": 1, "medium": 2, "low": 3}
    rows = sorted(rows, key=lambda j: (order.get(j.priority or "medium", 2), j.created_at))
    audit_staff_read(session, principal, "review")
    return [job_summary(j) for j in rows]


@router.patch("/{job_id}", summary="Felder korrigieren (wird neu bewertet und gemappt)")
def update(job_id: int, body: ReviewUpdate, principal: ReviewerPrincipal, session: DbSession) -> dict:
    job = _open_job(session, principal, job_id)
    stored_fields = (job.result_json or {}).get("fields", {})
    config = load_config(session, job.use_case_id, job.use_case_version)
    known = {f.name for f in config.fields_for(job.category or "")}
    unknown = set(body.fields) - known
    if unknown:
        raise HTTPException(422, f"Unbekannte Felder: {sorted(unknown)}")
    overrides = dict(body.fields)
    if body.summary is not None:
        overrides["summary"] = body.summary
    analysis = reevaluate(session, job, overrides)
    for name, value in body.fields.items():
        before = stored_fields.get(name, {}).get("value")
        after = analysis.fields[name].value if name in analysis.fields else value
        if before != after:
            session.add(Correction(tenant_id=job.tenant_id, job_id=job.id, use_case_id=job.use_case_id,
                                   category=job.category, field=name, before=before, after=after,
                                   user_id=principal.user_id))
    store_reviewed(job, analysis)
    session.add(job)
    session.commit()
    audit_principal(session, principal, "review.corrected", target_type="job", target_id=job.id,
                    details={"fields": sorted(body.fields)})
    return job_detail(job, deliveries_for(session, job.id))


@router.post("/{job_id}/reclassify", summary="Andere Kategorie wählen und neu auslesen")
async def reclassify(job_id: int, body: Reclassify, principal: ReviewerPrincipal, session: DbSession) -> dict:
    job = _open_job(session, principal, job_id)
    config = load_config(session, job.use_case_id, job.use_case_version)
    if config.category(body.category) is None:
        raise HTTPException(422, "Unbekannte Kategorie")
    use_case = session.get(UseCase, job.use_case_id)
    before = job.category
    try:
        analysis = await analyze(
            model_access.require(session.get(Tenant, job.tenant_id), job.model_id), config, email_input(job), job_id=job.id,
            use_case={"id": use_case.id, "slug": use_case.slug, "name": use_case.name},
            source=job.source, forced_category=body.category,
        )
    except LLMError as exc:
        raise HTTPException(502, f"Sprachmodell: {exc}") from exc
    except model_access.ModelNotAllowed as exc:
        raise HTTPException(403, {"code": "model_not_allowed", "message": str(exc)}) from exc
    apply_security(session, job, analysis)
    store_reviewed(job, analysis)
    session.add(Correction(tenant_id=job.tenant_id, job_id=job.id, use_case_id=job.use_case_id,
                           category=body.category, field="category", before=before, after=body.category,
                           user_id=principal.user_id))
    session.add(job)
    session.commit()
    audit_principal(session, principal, "review.reclassified", target_type="job", target_id=job.id,
                    details={"from": before, "to": body.category})
    return job_detail(job, deliveries_for(session, job.id))


@router.post("/{job_id}/approve", summary="Freigeben und zustellen")
def approve(job_id: int, principal: ReviewerPrincipal, session: DbSession, body: Optional[ApproveBody] = None) -> dict:
    job = _open_job(session, principal, job_id)
    if job.injection_suspected and not (body and body.confirm_risk):
        raise HTTPException(409, {"code": "risk_confirmation_required",
                                  "message": "Die Mail versucht vermutlich, das Sprachmodell zu manipulieren. "
                                             "Bitte Werte prüfen und die Freigabe ausdrücklich bestätigen."})
    bank = risk.needs_bank_verification(job.security)
    note = " ".join((body.verification_note if body else "").split())
    if bank and not (body and body.bank_verified and len(note) >= 5):
        raise HTTPException(409, {"code": "bank_verification_required", "message": risk.SECOND_CHANNEL_HINT
                                  + " Bitte bestätigen und angeben, wie und mit wem geprüft wurde."})
    if job.missing_fields:
        raise HTTPException(409, {"message": "Pflichtfelder fehlen", "missing_fields": job.missing_fields})
    if not job.payload_json:
        raise HTTPException(409, "Kein Payload: Mapping prüfen")
    connector_ids = config_connector_ids(session, job)
    if not connector_ids:
        raise HTTPException(409, "Für diese Kategorie ist kein Konnektor eingerichtet")
    details: dict[str, Any] = {k: True for k, on in (("confirmed_risk", job.injection_suspected),
                                                       ("bank_verified", bank)) if on}
    if bank:
        details["verification_note"] = note
    if _four_eyes(session, job, connector_ids):
        approvals = list((job.security or {}).get("approvals") or [])
        if principal.user_id is None:
            raise HTTPException(403, {"code": "four_eyes_user_required",
                                      "message": "Hochrisiko-Vorgänge geben nur angemeldete Personen frei"})
        if any(a.get("user_id") == principal.user_id for a in approvals):
            raise HTTPException(409, {"code": "second_approver_required", "message": FOUR_EYES_MESSAGE
                                      + _single_member_hint(session, job.tenant_id)})
        approvals.append({"user_id": principal.user_id, "at": utcnow().isoformat(timespec="seconds"), **details})
        job.security = {**(job.security or {}), "approvals": approvals}
        details["approval"] = len(approvals)
        if len(approvals) < 2:
            session.add(job)
            session.commit()
            audit_principal(session, principal, "review.first_approval", target_type="job", target_id=job.id,
                            details=details)
            return {**job_detail(job, deliveries_for(session, job.id)),
                    "approval_pending": FOUR_EYES_MESSAGE + _single_member_hint(session, job.tenant_id)}
    job.reviewed_by = principal.user_id
    job.reviewed_at = utcnow()
    session.add(job)
    session.commit()
    schedule_deliveries(session, job, connector_ids)
    audit_principal(session, principal, "review.approved", target_type="job", target_id=job.id,
                    details=details or None)
    return job_detail(job, deliveries_for(session, job.id))


@router.post("/{job_id}/reject", summary="Ablehnen, nichts wird zugestellt")
def reject(job_id: int, body: RejectBody, principal: ReviewerPrincipal, session: DbSession) -> dict:
    job = _open_job(session, principal, job_id)
    job.status = JobStatus.REJECTED
    job.reviewed_by = principal.user_id
    job.reviewed_at = utcnow()
    job.error_message = body.reason[:500] or None
    session.add(job)
    session.commit()
    audit_principal(session, principal, "review.rejected", target_type="job", target_id=job.id,
                    details={"reason": body.reason[:200]})
    return job_summary(job)


@router.post("/{job_id}/not-spam", summary="Kein Spam: Vorgang normal verarbeiten")
def release_spam(job_id: int, principal: ReviewerPrincipal, session: DbSession) -> dict:
    """Hebt das Spam-Urteil auf. Der Vorgang geht in die normale Verarbeitung (Sprachmodell, Regeln)."""
    job = get_job_for(session, principal.tenant_id, job_id)
    if job.status != JobStatus.SPAM:
        raise HTTPException(409, "Vorgang ist nicht als Spam markiert")
    security = dict(job.security or {})
    spam = dict(security.get("spam") or {})
    spam["released_by"] = principal.user_id
    spam["released_at"] = utcnow().isoformat(timespec="seconds")
    security["spam"] = spam
    job.security = security
    job.status = JobStatus.QUEUED
    job.review_reasons = []
    job.completed_at = None
    job.next_attempt_at = utcnow()
    job.updated_at = utcnow()
    session.add(job)
    session.commit()
    audit_principal(session, principal, "spam.released", target_type="job", target_id=job.id,
                    details={"score": spam.get("score")})
    return job_summary(job)
