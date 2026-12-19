"""Prüf-Warteschlange: unsichere Vorgänge bestätigen, korrigieren, freigeben oder ablehnen."""
from __future__ import annotations

from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from sqlmodel import select

from ..audit import audit_principal
from ..db import Correction, Job, JobStatus, UseCase, utcnow
from ..deps import DbSession, ReviewerPrincipal
from ..llm.base import LLMError
from ..llm.registry import get_model
from ..pipeline.analyze import analyze
from ..services.jobs import (
    config_connector_ids,
    email_input,
    reevaluate,
    schedule_deliveries,
    store_reviewed,
)
from ..services.usecases import load_config
from .jobs import deliveries_for, get_job_for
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
            get_model(job.model_id), config, email_input(job), job_id=job.id,
            use_case={"id": use_case.id, "slug": use_case.slug, "name": use_case.name},
            source=job.source, forced_category=body.category,
        )
    except LLMError as exc:
        raise HTTPException(502, f"Sprachmodell: {exc}") from exc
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
def approve(job_id: int, principal: ReviewerPrincipal, session: DbSession) -> dict:
    job = _open_job(session, principal, job_id)
    if job.missing_fields:
        raise HTTPException(409, {"message": "Pflichtfelder fehlen", "missing_fields": job.missing_fields})
    if not job.payload_json:
        raise HTTPException(409, "Kein Payload: Mapping prüfen")
    connector_ids = config_connector_ids(session, job)
    if not connector_ids:
        raise HTTPException(409, "Für diese Kategorie ist kein Konnektor eingerichtet")
    job.reviewed_by = principal.user_id
    job.reviewed_at = utcnow()
    session.add(job)
    session.commit()
    schedule_deliveries(session, job, connector_ids)
    audit_principal(session, principal, "review.approved", target_type="job", target_id=job.id)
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
