from __future__ import annotations

from collections import Counter
from typing import Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlmodel import select

from .. import ratelimit
from ..audit import audit_principal
from ..config import settings
from ..db import Delivery, Job, JobStatus
from ..deps import CurrentPrincipal, DbSession, ReviewerPrincipal
from ..services.jobs import DuplicateMessage, create_job, requeue_job, retry_delivery
from ..services.limits import check_email_size, enforce
from ..services.usecases import find_use_case
from .serializers import job_detail, job_summary

router = APIRouter(tags=["jobs"])


class IngestRequest(BaseModel):
    use_case: str | int = Field(description="ID oder Kürzel des Use-Cases")
    text: str = Field(min_length=1, max_length=200_000)
    subject: Optional[str] = Field(default=None, max_length=500)
    sender_email: Optional[str] = Field(default=None, max_length=254)
    sender_name: Optional[str] = Field(default=None, max_length=200)
    message_id: Optional[str] = Field(default=None, max_length=500)
    in_reply_to: Optional[str] = Field(default=None, max_length=500)
    model_id: Optional[str] = Field(default=None, max_length=100)


def get_job_for(session, tenant_id: int, job_id: int) -> Job:
    job = session.get(Job, job_id)
    if job is None or job.tenant_id != tenant_id:
        raise HTTPException(404, "Vorgang nicht gefunden")
    return job


def deliveries_for(session, job_id: int) -> list[Delivery]:
    return list(session.exec(select(Delivery).where(Delivery.job_id == job_id).order_by(Delivery.id)).all())


@router.post("/ingest", status_code=202, summary="Mail einliefern (API-Key oder Login)")
def ingest(body: IngestRequest, principal: CurrentPrincipal, session: DbSession) -> dict:
    check_email_size(body.text)
    ratelimit.hit("ingest", f"tenant:{principal.tenant_id}", settings.rate_limit_ingest_per_minute)
    if principal.user is not None and principal.role is None:
        raise HTTPException(403, "Keine Berechtigung")
    use_case = find_use_case(session, principal.tenant_id, body.use_case)
    enforce(session, principal.tenant, "max_jobs_per_day")
    try:
        job = create_job(
            session,
            tenant_id=principal.tenant_id,
            use_case=use_case,
            text=body.text,
            model_id=body.model_id,
            subject=body.subject,
            sender_email=body.sender_email,
            sender_name=body.sender_name,
            message_id=body.message_id,
            in_reply_to=body.in_reply_to,
            source="api" if principal.api_key else "admin",
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except DuplicateMessage as exc:
        raise HTTPException(409, {"message": str(exc), "job_id": exc.job_id}) from exc
    return {"job_id": job.id, "status": job.status, "use_case_version": job.use_case_version}


@router.get("/jobs")
def list_jobs(
    principal: ReviewerPrincipal,
    session: DbSession,
    status: Optional[list[JobStatus]] = Query(default=None),
    use_case_id: Optional[int] = None,
    q: Optional[str] = None,
    quarantine: Optional[bool] = Query(default=None, description="Nur Vorgänge mit Verdacht auf Manipulation"),
    limit: int = Query(default=50, le=200),
    offset: int = 0,
) -> dict:
    query = select(Job).where(Job.tenant_id == principal.tenant_id)
    if status:
        query = query.where(Job.status.in_(status))
    else:
        query = query.where(Job.status != JobStatus.SPAM)  # Spam nur in der eigenen Ansicht
    if quarantine is not None:
        query = query.where(Job.injection_suspected == quarantine)
    if use_case_id:
        query = query.where(Job.use_case_id == use_case_id)
    if q:
        like = f"%{q}%"
        query = query.where(or_(Job.subject.ilike(like), Job.sender_email.ilike(like), Job.input_text.ilike(like)))
    rows = session.exec(query.order_by(Job.id.desc()).offset(offset).limit(limit + 1)).all()
    return {"items": [job_summary(j) for j in rows[:limit]], "has_more": len(rows) > limit}


@router.get("/jobs/overview", summary="Anzahl Vorgänge je Status")
def overview(principal: ReviewerPrincipal, session: DbSession) -> dict:
    statuses = session.exec(select(Job.status).where(Job.tenant_id == principal.tenant_id)).all()
    return {"by_status": dict(Counter(s.value for s in statuses)), "total": len(statuses)}


@router.get("/jobs/{job_id}")
def get_job(job_id: int, principal: CurrentPrincipal, session: DbSession) -> dict:
    job = get_job_for(session, principal.tenant_id, job_id)
    return job_detail(job, deliveries_for(session, job.id))


@router.post("/jobs/{job_id}/retry", summary="Verarbeitung neu starten")
def retry_job(job_id: int, principal: ReviewerPrincipal, session: DbSession) -> dict:
    job = get_job_for(session, principal.tenant_id, job_id)
    if job.status not in (JobStatus.FAILED, JobStatus.NEEDS_REVIEW, JobStatus.REJECTED):
        raise HTTPException(409, "Nur fehlgeschlagene, abgelehnte oder offene Vorgänge lassen sich neu verarbeiten")
    requeue_job(session, job)
    audit_principal(session, principal, "job.requeued", target_type="job", target_id=job.id)
    return job_summary(job)


@router.post("/deliveries/{delivery_id}/retry", summary="Zustellung erneut versuchen")
def retry(delivery_id: int, principal: ReviewerPrincipal, session: DbSession) -> dict:
    delivery = session.get(Delivery, delivery_id)
    if delivery is None or delivery.tenant_id != principal.tenant_id:
        raise HTTPException(404, "Zustellung nicht gefunden")
    retry_delivery(session, delivery)
    audit_principal(session, principal, "delivery.retried", target_type="delivery", target_id=delivery.id,
                    details={"job_id": delivery.job_id})
    return {"ok": True}
