from __future__ import annotations

import hashlib
import json
from collections import Counter
from typing import Optional

from fastapi import APIRouter, Header, HTTPException, Query, Response
from pydantic import BaseModel, Field
from sqlalchemy import or_
from sqlmodel import select

from .. import ratelimit
from ..audit import audit_principal
from ..config import settings
from ..db import Delivery, Job, JobStatus, Membership
from ..deps import AdminPrincipal, CurrentPrincipal, DbSession, ReviewerPrincipal
from ..services.jobs import (
    DuplicateMessage,
    create_job,
    delete_jobs,
    requeue_job,
    retry_delivery,
    sender_condition,
)
from ..services.limits import check_email_size, enforce
from ..services.model_access import ModelNotAllowed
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


def audit_staff_read(session, principal, what: str, target_id: int | None = None) -> None:
    """Superadmins (Betreiber) sehen Vorgänge fremder Mandanten nur mit Protokolleintrag im Mandanten."""
    user = principal.user
    if user is None or not user.is_superadmin or principal.tenant is None:
        return
    member = session.exec(select(Membership.id).where(Membership.user_id == user.id,
                                                      Membership.tenant_id == principal.tenant_id)).first()
    if member is None:
        audit_principal(session, principal, "staff.read", target_type="job" if target_id else "jobs",
                        target_id=target_id, details={"view": what})


def get_job_for(session, tenant_id: int, job_id: int) -> Job:
    job = session.get(Job, job_id)
    if job is None or job.tenant_id != tenant_id:
        raise HTTPException(404, "Vorgang nicht gefunden")
    return job


def deliveries_for(session, job_id: int) -> list[Delivery]:
    return list(session.exec(select(Delivery).where(Delivery.job_id == job_id).order_by(Delivery.id)).all())


def ingest_key(idempotency_key: str | None, message_id: str | None) -> str | None:
    """Schlüssel gegen doppeltes Einliefern: Header Idempotency-Key, sonst die Message-ID (je Mandant)."""
    if idempotency_key and idempotency_key.strip():
        raw = "key:" + idempotency_key.strip()
    elif message_id and message_id.strip():
        raw = "mid:" + message_id.strip().strip("<>").lower()
    else:
        return None
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def body_sha256(body: BaseModel) -> str:
    """Hash des kanonischen Bodys: alle Felder, Schlüssel sortiert, ohne Leerraum, UTF-8."""
    canonical = json.dumps(body.model_dump(mode="json"), sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


@router.post("/ingest", status_code=202, summary="Mail einliefern (API-Key oder Login)",
             description="Wiederholte Einlieferungen mit demselben Header `Idempotency-Key` (oder ohne Header mit "
                         "derselben `message_id`) legen keinen zweiten Vorgang an: die Antwort nennt den bestehenden "
                         "Vorgang mit `duplicate: true` (Status 200). Derselbe `Idempotency-Key` mit anderem Inhalt "
                         "(Hash über den kanonischen Body) ergibt `409` mit dem Code `idempotency_conflict`.")
def ingest(
    body: IngestRequest,
    principal: CurrentPrincipal,
    session: DbSession,
    response: Response,
    idempotency_key: Optional[str] = Header(default=None, alias="Idempotency-Key", max_length=200),
) -> dict:
    check_email_size(body.text)
    ratelimit.hit("ingest", f"tenant:{principal.tenant_id}", settings.rate_limit_ingest_per_minute)
    if principal.user is not None and principal.role is None:
        raise HTTPException(403, "Keine Berechtigung")
    use_case = find_use_case(session, principal.tenant_id, body.use_case)
    enforce(session, principal.tenant, "max_jobs_per_day")
    keyed = bool(idempotency_key and idempotency_key.strip())
    digest = body_sha256(body) if keyed else None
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
            ingest_key=ingest_key(idempotency_key, body.message_id),
            ingest_body_sha256=digest,
        )
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except ModelNotAllowed as exc:
        raise HTTPException(403, {"code": "model_not_allowed", "message": str(exc)}) from exc
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc
    except DuplicateMessage as exc:
        key = ingest_key(idempotency_key, body.message_id)
        existing = (session.get(Job, exc.job_id) if exc.job_id else
                    session.exec(select(Job).where(Job.tenant_id == principal.tenant_id, Job.ingest_key == key)).first()
                    if key else None)
        if existing is None or existing.tenant_id != principal.tenant_id:  # gleichzeitig eingeliefert
            raise HTTPException(409, {"message": str(exc), "job_id": exc.job_id}) from exc
        if keyed and existing.ingest_body_sha256 and existing.ingest_body_sha256 != digest:
            raise HTTPException(409, {"code": "idempotency_conflict",
                                      "message": "Dieser Idempotency-Key wurde schon mit anderem Inhalt verwendet.",
                                      "job_id": existing.id}) from exc
        response.status_code = 200
        return {"job_id": existing.id, "status": existing.status, "use_case_version": existing.use_case_version,
                "duplicate": True}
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
    audit_staff_read(session, principal, "list")
    return {"items": [job_summary(j) for j in rows[:limit]], "has_more": len(rows) > limit}


@router.get("/jobs/overview", summary="Anzahl Vorgänge je Status")
def overview(principal: ReviewerPrincipal, session: DbSession) -> dict:
    statuses = session.exec(select(Job.status).where(Job.tenant_id == principal.tenant_id)).all()
    return {"by_status": dict(Counter(s.value for s in statuses)), "total": len(statuses)}


@router.get("/jobs/{job_id}")
def get_job(job_id: int, principal: CurrentPrincipal, session: DbSession) -> dict:
    job = get_job_for(session, principal.tenant_id, job_id)
    audit_staff_read(session, principal, "detail", job.id)
    return job_detail(job, deliveries_for(session, job.id))


@router.delete("/jobs/{job_id}", summary="Vorgang mit Ergebnis, Prüfungen und Zustellungen löschen (Betroffenenrechte)")
def delete_job(job_id: int, principal: AdminPrincipal, session: DbSession) -> dict:
    job = get_job_for(session, principal.tenant_id, job_id)
    deleted = delete_jobs(session, Job.id == job.id)
    session.commit()
    audit_principal(session, principal, "job.deleted", target_type="job", target_id=job_id)
    return {"deleted": deleted}


class SenderDeletion(BaseModel):
    sender: str = Field(min_length=3, max_length=254, description="E-Mail-Adresse oder Domain (z. B. @example.org)")
    confirm: bool = Field(default=False, description="Muss true sein")


@router.post("/jobs/delete-by-sender", summary="Alle Vorgänge eines Absenders oder einer Domain löschen")
def delete_by_sender(body: SenderDeletion, principal: AdminPrincipal, session: DbSession) -> dict:
    sender = body.sender.strip().lower()
    if any(c in sender for c in " %_*,;<>") or "." not in sender:
        raise HTTPException(422, "Bitte eine E-Mail-Adresse oder Domain angeben, z. B. kim@example.org oder @example.org")
    if not body.confirm:
        raise HTTPException(422, {"code": "confirm_required", "message": "Bitte das Löschen ausdrücklich bestätigen"})
    deleted = delete_jobs(session, Job.tenant_id == principal.tenant_id, sender_condition(sender))
    session.commit()
    # Im Protokoll keine Adresse im Klartext: Prüfsumme, Art (Adresse/Domain) und Anzahl
    audit_principal(session, principal, "jobs.deleted_by_sender", target_type="jobs",
                    details={"sender_sha256": hashlib.sha256(sender.encode()).hexdigest(),
                             "scope": "address" if "@" in sender and not sender.startswith("@") else "domain",
                             "deleted": deleted})
    return {"deleted": deleted}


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
