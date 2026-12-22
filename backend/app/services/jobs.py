"""Lebenslauf eines Vorgangs: anlegen, verarbeiten, prüfen, zustellen."""
from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from .. import monitoring
from ..audit import audit
from ..config import settings
from ..connectors import DeliveryError, deliver
from ..db import Connector, Delivery, DeliveryStatus, Job, JobStatus, UseCase, utcnow
from ..llm.base import LLMError
from ..llm.registry import get_model
from ..pipeline.analyze import (
    Analysis,
    EmailInput,
    analyze,
    apply_mapping,
    evaluate,
    mapping_context,
)
from .usecases import load_config

logger = logging.getLogger(__name__)


class DuplicateMessage(Exception):
    def __init__(self, job_id: int | None):
        super().__init__("Mail wurde bereits verarbeitet")
        self.job_id = job_id


def backoff(attempt: int) -> timedelta:
    return timedelta(seconds=min(settings.retry_base_seconds * (2 ** max(attempt - 1, 0)), 3600))


def email_input(job: Job) -> EmailInput:
    return EmailInput(
        text=job.input_text,
        subject=job.subject,
        sender_email=job.sender_email,
        sender_name=job.sender_name,
        message_id=job.message_id,
        received_at=job.created_at.isoformat() if job.created_at else None,
    )


# Anlegen ------------------------------------------------------------------------------
def create_job(
    session: Session,
    *,
    tenant_id: int,
    use_case: UseCase,
    text: str,
    model_id: str | None = None,
    subject: str | None = None,
    sender_email: str | None = None,
    sender_name: str | None = None,
    message_id: str | None = None,
    in_reply_to: str | None = None,
    mailbox_id: int | None = None,
    source: str = "api",
    attachments: list[dict[str, Any]] | None = None,
) -> Job:
    if not use_case.active:
        raise ValueError("Use-Case ist deaktiviert")
    config = load_config(session, use_case.id, use_case.current_version)
    chosen = model_id or config.default_model or settings.llm_default_model
    get_model(chosen)  # wirft KeyError bei unbekanntem Modell
    if mailbox_id and message_id:
        existing = session.exec(
            select(Job).where(Job.mailbox_id == mailbox_id, Job.message_id == message_id)
        ).first()
        if existing:
            raise DuplicateMessage(existing.id)
    job = Job(
        tenant_id=tenant_id,
        use_case_id=use_case.id,
        use_case_version=use_case.current_version,
        mailbox_id=mailbox_id,
        source=source,
        message_id=message_id,
        in_reply_to=in_reply_to,
        sender_email=sender_email,
        sender_name=sender_name,
        subject=subject,
        input_text=text,
        model_id=chosen,
        attachments=attachments or None,
    )
    session.add(job)
    try:
        session.commit()
    except IntegrityError as exc:
        session.rollback()
        raise DuplicateMessage(None) from exc
    session.refresh(job)
    return job


# Worker: Jobs ----------------------------------------------------------------------------
def acquire_next_job(session: Session) -> Job | None:
    now = utcnow()
    statement = (
        select(Job)
        .where(Job.status == JobStatus.QUEUED, Job.next_attempt_at <= now)
        .order_by(Job.next_attempt_at, Job.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    job = session.exec(statement).first()
    if job is None:
        session.rollback()
        return None
    job.status = JobStatus.PROCESSING
    job.started_at = now
    job.updated_at = now
    job.attempts += 1
    session.add(job)
    session.commit()
    session.refresh(job)
    return job


def _store_analysis(job: Job, analysis: Analysis) -> None:
    job.category = analysis.category
    job.classification_confidence = analysis.classification_confidence
    job.confidence = analysis.confidence
    job.priority = analysis.priority
    job.result_json = analysis.to_result_json()
    job.payload_json = analysis.payload
    job.missing_fields = analysis.missing_fields
    job.review_reasons = analysis.review_reasons


async def process_job(session: Session, job: Job) -> Job:
    use_case = session.get(UseCase, job.use_case_id)
    config = load_config(session, job.use_case_id, job.use_case_version)
    try:
        model = get_model(job.model_id)
        analysis = await analyze(
            model,
            config,
            email_input(job),
            job_id=job.id,
            use_case={"id": use_case.id, "slug": use_case.slug, "name": use_case.name},
            source=job.source,
        )
    except (LLMError, KeyError) as exc:
        job.error_message = str(exc)[:2000]
        job.updated_at = utcnow()
        if job.attempts < settings.worker_max_attempts:
            job.status = JobStatus.QUEUED
            job.next_attempt_at = utcnow() + backoff(job.attempts)
            logger.warning("Job %s: Versuch %s fehlgeschlagen (%s), neuer Versuch geplant",
                           job.id, job.attempts, exc.__class__.__name__)
        else:
            job.status = JobStatus.FAILED
            job.completed_at = utcnow()
            audit(session, "job.failed", tenant_id=job.tenant_id, target_type="job", target_id=job.id,
                  details={"error": exc.__class__.__name__}, commit=False)
        session.add(job)
        session.commit()
        if job.status == JobStatus.FAILED:
            emit_job_event(job, "failed")
        return job

    _store_analysis(job, analysis)
    job.error_message = None
    job.llm_usage = analysis.usage
    job.completed_at = utcnow()
    job.updated_at = utcnow()
    if analysis.needs_review:
        job.status = JobStatus.NEEDS_REVIEW
        session.add(job)
        session.commit()
        emit_job_event(job, "review")
    else:
        job.status = JobStatus.READY
        session.add(job)
        session.commit()
        schedule_deliveries(session, job, config_connector_ids(session, job))
    return job


def _ms_since(start: datetime | None) -> int:
    if start is None:
        return 0
    from datetime import timezone

    start = start if start.tzinfo else start.replace(tzinfo=timezone.utc)
    return max(int((utcnow() - start).total_seconds() * 1000), 0)


def emit_job_event(job: Job, outcome: str) -> None:
    """Monitoring: Ergebnis eines Vorgangs, Dauer seit Eingang, Anbieter des Modells."""
    try:
        model = get_model(job.model_id)
        provider = monitoring.provider_label(model.provider, getattr(model.config, "base_url", None))
    except KeyError:
        return
    monitoring.emit("worker", "job", outcome=outcome, duration_ms=_ms_since(job.created_at), provider=provider)


def config_connector_ids(session: Session, job: Job) -> list[int]:
    config = load_config(session, job.use_case_id, job.use_case_version)
    cat = config.category(job.category)
    return list(cat.connector_ids) if cat else []


# Zustellung ----------------------------------------------------------------------------
def schedule_deliveries(session: Session, job: Job, connector_ids: list[int]) -> list[Delivery]:
    if not job.payload_json:
        raise ValueError("Kein Payload zum Zustellen")
    created = []
    for cid in connector_ids:
        connector = session.get(Connector, cid)
        if connector is None or connector.tenant_id != job.tenant_id or not connector.active:
            continue
        existing = session.exec(select(Delivery).where(Delivery.job_id == job.id, Delivery.connector_id == cid)).first()
        if existing:
            existing.request_payload = job.payload_json
            existing.status = DeliveryStatus.PENDING
            existing.next_attempt_at = utcnow()
            existing.attempts = 0
            existing.last_error = None
            session.add(existing)
            created.append(existing)
            continue
        delivery = Delivery(
            tenant_id=job.tenant_id,
            job_id=job.id,
            connector_id=cid,
            idempotency_key=f"ilab-{job.tenant_id}-{job.id}-{cid}",
            request_payload=job.payload_json,
        )
        session.add(delivery)
        created.append(delivery)
    job.status = JobStatus.DELIVERING if created else JobStatus.NEEDS_REVIEW
    if not created and "no_connector" not in job.review_reasons:
        job.review_reasons = [*job.review_reasons, "no_connector"]
    job.updated_at = utcnow()
    session.add(job)
    session.commit()
    return created


def acquire_next_delivery(session: Session) -> Delivery | None:
    now = utcnow()
    statement = (
        select(Delivery)
        .where(Delivery.status == DeliveryStatus.PENDING, Delivery.next_attempt_at <= now)
        .order_by(Delivery.next_attempt_at, Delivery.id)
        .limit(1)
        .with_for_update(skip_locked=True)
    )
    delivery = session.exec(statement).first()
    if delivery is None:
        session.rollback()
        return None
    delivery.status = DeliveryStatus.DELIVERING
    delivery.attempts += 1
    delivery.updated_at = now
    session.add(delivery)
    session.commit()
    session.refresh(delivery)
    return delivery


def _update_job_after_delivery(session: Session, job_id: int) -> None:
    job = session.get(Job, job_id)
    if job is None:
        return
    statuses = [d.status for d in session.exec(select(Delivery).where(Delivery.job_id == job_id)).all()]
    before = job.status
    if statuses and all(s == DeliveryStatus.DELIVERED for s in statuses):
        job.status = JobStatus.DELIVERED
    elif any(s == DeliveryStatus.FAILED for s in statuses) and not any(
        s in (DeliveryStatus.PENDING, DeliveryStatus.DELIVERING) for s in statuses
    ):
        job.status = JobStatus.FAILED
        job.error_message = "Zustellung fehlgeschlagen"
    job.updated_at = utcnow()
    session.add(job)
    session.commit()
    if job.status != before and job.status in (JobStatus.DELIVERED, JobStatus.FAILED):
        emit_job_event(job, "delivered" if job.status == JobStatus.DELIVERED else "failed")


async def process_delivery(session: Session, delivery: Delivery) -> Delivery:
    connector = session.get(Connector, delivery.connector_id)
    try:
        if connector is None or not connector.active:
            raise DeliveryError("Konnektor fehlt oder ist deaktiviert", retryable=False)
        result = await deliver(connector, delivery.request_payload, delivery.idempotency_key)
    except DeliveryError as exc:
        delivery.last_error = str(exc)
        delivery.response_status = exc.status_code
        delivery.response_body = exc.body if isinstance(exc.body, dict) else None
        if exc.retryable and delivery.attempts < settings.delivery_max_attempts:
            delivery.status = DeliveryStatus.PENDING
            delivery.next_attempt_at = utcnow() + backoff(delivery.attempts)
            outcome = "retry"
        else:
            delivery.status = DeliveryStatus.FAILED
            outcome = "failed"
            audit(session, "delivery.failed", tenant_id=delivery.tenant_id, target_type="delivery",
                  target_id=delivery.id, details={"job_id": delivery.job_id, "status_code": exc.status_code},
                  commit=False)
    except Exception as exc:  # noqa: BLE001 - z. B. kaputte Konfiguration
        delivery.last_error = f"Zustellung fehlgeschlagen ({exc.__class__.__name__})"
        delivery.status = DeliveryStatus.FAILED
        outcome = "failed"
    else:
        delivery.status = DeliveryStatus.DELIVERED
        delivery.response_status = result.status_code
        delivery.response_body = result.body
        delivery.external_reference = result.reference
        delivery.delivered_at = utcnow()
        delivery.last_error = None
        outcome = "ok"
        audit(session, "delivery.delivered", tenant_id=delivery.tenant_id, target_type="delivery",
              target_id=delivery.id, details={"job_id": delivery.job_id, "reference": result.reference}, commit=False)
    delivery.updated_at = utcnow()
    session.add(delivery)
    session.commit()
    if connector is not None:
        monitoring.emit("worker", "delivery", outcome=outcome, connector=connector.type.value)
    _update_job_after_delivery(session, delivery.job_id)
    return delivery


def retry_delivery(session: Session, delivery: Delivery) -> Delivery:
    delivery.status = DeliveryStatus.PENDING
    delivery.next_attempt_at = utcnow()
    delivery.attempts = 0
    session.add(delivery)
    job = session.get(Job, delivery.job_id)
    if job:
        job.status = JobStatus.DELIVERING
        session.add(job)
    session.commit()
    return delivery


def requeue_job(session: Session, job: Job) -> Job:
    job.status = JobStatus.QUEUED
    job.attempts = 0
    job.next_attempt_at = utcnow()
    job.error_message = None
    session.add(job)
    session.commit()
    return job


# Prüfung --------------------------------------------------------------------------------
def reevaluate(session: Session, job: Job, overrides: dict[str, Any], category: str | None = None) -> Analysis:
    """Baut die Bewertung aus dem gespeicherten Ergebnis neu auf, mit korrigierten Werten."""
    config = load_config(session, job.use_case_id, job.use_case_version)
    stored = job.result_json or {}
    stored_fields: dict[str, Any] = stored.get("fields", {})
    raw_fields = {}
    for name, item in stored_fields.items():
        raw_fields[name] = {
            "value": item.get("value"),
            "evidence": item.get("evidence"),
            "confidence": item.get("confidence_label", "low"),
            "corrected": item.get("corrected", False),
        }
    for name, value in overrides.items():
        base = raw_fields.get(name, {"evidence": None})
        # Der alte Beleg passt nur, wenn der Wert unverändert bestätigt wurde
        evidence = base.get("evidence") if value == base.get("value") else None
        raw_fields[name] = {"value": value, "evidence": evidence, "confidence": "high", "corrected": True}
    classification = {
        "category": category or job.category,
        "confidence_value": 1.0 if category else stored.get("classification_confidence", 0.45),
        "reason": stored.get("classification_reason", ""),
    }
    extraction = {"summary": overrides.get("summary", stored.get("summary", "")), "fields": raw_fields}
    analysis = evaluate(config, classification["category"], classification, extraction, stored.get("text", job.input_text))
    use_case = session.get(UseCase, job.use_case_id)
    context = mapping_context(
        analysis,
        config,
        job_id=job.id,
        use_case={"id": use_case.id, "slug": use_case.slug, "name": use_case.name},
        email=email_input(job),
        source=job.source,
    )
    apply_mapping(analysis, config, context)
    return analysis


def store_reviewed(job: Job, analysis: Analysis) -> None:
    _store_analysis(job, analysis)
    job.updated_at = utcnow()


def is_due(value: datetime | None) -> bool:
    return value is None or value <= utcnow()


__all__ = [
    "DuplicateMessage",
    "acquire_next_delivery",
    "acquire_next_job",
    "backoff",
    "config_connector_ids",
    "create_job",
    "email_input",
    "process_delivery",
    "process_job",
    "reevaluate",
    "requeue_job",
    "retry_delivery",
    "schedule_deliveries",
    "store_reviewed",
]
