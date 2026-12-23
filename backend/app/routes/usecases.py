from __future__ import annotations

import logging
from collections import Counter
from dataclasses import asdict
from typing import Any, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field, ValidationError
from sqlalchemy import func
from sqlmodel import select

from .. import ratelimit
from ..audit import audit_principal
from ..config import settings
from ..db import Correction, Job, UseCase, UseCaseVersion
from ..deps import AdminPrincipal, DbSession, ReviewerPrincipal
from ..llm.base import LLMError
from ..pipeline.analyze import EmailInput, analyze
from ..services import model_access
from ..services.limits import check_email_size, enforce
from ..services.usecases import (
    get_use_case,
    get_version,
    load_config,
    save_version,
    slugify,
)
from ..usecases.config import validate_config
from ..usecases.mapping import MappingError, render_mapping
from ..usecases.schema_builder import classification_schema, extraction_schema
from .serializers import use_case_out, version_out

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/usecases", tags=["use cases"])


class UseCaseCreate(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: Optional[str] = Field(default=None, max_length=60)
    description: str = Field(default="", max_length=2_000)
    config: dict[str, Any]


class UseCaseUpdate(BaseModel):
    name: Optional[str] = Field(default=None, min_length=2, max_length=120)
    description: Optional[str] = Field(default=None, max_length=2_000)
    active: Optional[bool] = None


class ConfigUpdate(BaseModel):
    config: dict[str, Any]
    note: str = Field(default="", max_length=500)


class DryRunRequest(BaseModel):
    text: str = Field(min_length=1, max_length=200_000)
    subject: Optional[str] = Field(default=None, max_length=998)
    sender_email: Optional[str] = Field(default=None, max_length=254)
    sender_name: Optional[str] = Field(default=None, max_length=200)
    model_id: Optional[str] = Field(default=None, max_length=100)
    category: Optional[str] = Field(default=None, max_length=48)
    config: Optional[dict[str, Any]] = Field(default=None, description="Ungespeicherte Konfiguration testen")


class RenderRequest(BaseModel):
    mapping: Any
    context: dict[str, Any]


def _validation_error(exc: ValidationError) -> HTTPException:
    errors = [
        {"loc": ".".join(str(p) for p in err["loc"]), "msg": err["msg"]}
        for err in exc.errors(include_url=False, include_context=False)
    ]
    return HTTPException(422, {"message": "Konfiguration ist ungültig", "errors": errors})


@router.get("")
def list_use_cases(principal: ReviewerPrincipal, session: DbSession) -> list[dict]:
    rows = session.exec(select(UseCase).where(UseCase.tenant_id == principal.tenant_id).order_by(UseCase.name)).all()
    counts = dict(
        session.exec(
            select(Job.use_case_id, func.count()).where(Job.tenant_id == principal.tenant_id).group_by(Job.use_case_id)
        ).all()
    )
    out = []
    for uc in rows:
        config = get_version(session, uc.id, uc.current_version).config
        out.append(
            {
                **use_case_out(uc),
                "category_count": len(config.get("categories", [])),
                "categories": [{"key": c["key"], "label": c["label"]} for c in config.get("categories", [])],
                "job_count": counts.get(uc.id, 0),
            }
        )
    return out


def _config_ratelimit(principal) -> None:
    ratelimit.hit("config-save", f"tenant:{principal.tenant_id}", settings.rate_limit_config_saves_per_minute)


def review_first(config: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(config, dict) or not isinstance(config.get("categories"), list):
        return config
    categories = [{**c, "auto_deliver": c.get("auto_deliver", False)} if isinstance(c, dict) else c
                  for c in config["categories"]]
    return {**config, "categories": categories}


def _check_model(principal, config: Any) -> None:
    """Standardmodell des Anwendungsfalls: nur Modelle, die der Mandant nutzen darf (model_access)."""
    model_id = config.get("default_model") if isinstance(config, dict) else None
    if not model_id:
        return
    try:
        model_access.require_default(principal.tenant, str(model_id))
    except KeyError:
        return  # unbekannte Modelle meldet die Prüfung der Konfiguration bzw. der Vorgang selbst
    except model_access.ModelNotAllowed as exc:
        raise HTTPException(403, {"code": "model_not_allowed", "message": str(exc)}) from exc


@router.post("", status_code=201)
def create_use_case(body: UseCaseCreate, principal: AdminPrincipal, session: DbSession) -> dict:
    _config_ratelimit(principal)
    enforce(session, principal.tenant, "max_use_cases")
    slug = slugify(body.slug or body.name)
    exists = session.exec(
        select(UseCase).where(UseCase.tenant_id == principal.tenant_id, UseCase.slug == slug)
    ).first()
    if exists:
        raise HTTPException(409, f"Kürzel '{slug}' ist schon vergeben")
    # Neue Anwendungsfälle: erst prüfen, dann automatisch zustellen. Ohne ausdrückliche Angabe steht
    # auto_deliver deshalb auf false; gespeicherte Konfigurationen behalten den bisherigen Standard (true).
    body.config = review_first(body.config)
    try:
        validate_config(body.config)
    except ValidationError as exc:
        raise _validation_error(exc) from exc
    _check_model(principal, body.config)
    use_case = UseCase(tenant_id=principal.tenant_id, name=body.name, slug=slug, description=body.description)
    session.add(use_case)
    session.commit()
    session.refresh(use_case)
    version = save_version(session, use_case, body.config, user_id=principal.user_id, note="Angelegt", first=True)
    audit_principal(session, principal, "use_case.created", target_type="use_case", target_id=use_case.id,
                    details={"slug": slug})
    return use_case_out(use_case, version.config)


@router.post("/validate", summary="Konfiguration prüfen, ohne zu speichern")
def validate(body: ConfigUpdate, principal: AdminPrincipal) -> dict:
    try:
        config = validate_config(body.config)
    except ValidationError as exc:
        raise _validation_error(exc) from exc
    return {
        "ok": True,
        "config": config.model_dump(mode="json"),
        "schemas": {
            "classification": classification_schema(config),
            "extraction": {c.key: extraction_schema(config, c.key) for c in config.categories},
        },
    }


@router.post("/render-mapping", summary="Mapping mit einem Beispielkontext rendern (Live-Vorschau)")
def render(body: RenderRequest, principal: AdminPrincipal) -> dict:
    ratelimit.hit("render-mapping", f"user:{principal.user_id}", settings.rate_limit_render_mapping_per_minute)
    try:
        return {"ok": True, "payload": render_mapping(body.mapping, body.context)}
    except MappingError as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:  # noqa: BLE001 - nichts Internes nach außen geben
        logger.warning("Mapping-Vorschau fehlgeschlagen (%s)", exc.__class__.__name__)
        raise HTTPException(400, {"code": "mapping_failed", "message": "Mapping konnte nicht gerendert werden"}) from None


@router.get("/{use_case_id}")
def get_one(use_case_id: int, principal: ReviewerPrincipal, session: DbSession) -> dict:
    uc = get_use_case(session, principal.tenant_id, use_case_id)
    return use_case_out(uc, get_version(session, uc.id, uc.current_version).config)


@router.patch("/{use_case_id}")
def update_meta(use_case_id: int, body: UseCaseUpdate, principal: AdminPrincipal, session: DbSession) -> dict:
    uc = get_use_case(session, principal.tenant_id, use_case_id)
    for key, value in body.model_dump(exclude_none=True).items():
        setattr(uc, key, value)
    session.add(uc)
    session.commit()
    audit_principal(session, principal, "use_case.updated", target_type="use_case", target_id=uc.id,
                    details=body.model_dump(exclude_none=True))
    return use_case_out(uc)


@router.put("/{use_case_id}/config", summary="Neue Version der Konfiguration speichern")
def update_config(use_case_id: int, body: ConfigUpdate, principal: AdminPrincipal, session: DbSession) -> dict:
    uc = get_use_case(session, principal.tenant_id, use_case_id)
    _config_ratelimit(principal)
    _check_model(principal, body.config)
    try:
        version = save_version(session, uc, body.config, user_id=principal.user_id, note=body.note)
    except ValidationError as exc:
        raise _validation_error(exc) from exc
    audit_principal(session, principal, "use_case.config_saved", target_type="use_case", target_id=uc.id,
                    details={"version": version.version, "note": body.note[:200]})
    return use_case_out(uc, version.config)


@router.get("/{use_case_id}/versions")
def versions(use_case_id: int, principal: AdminPrincipal, session: DbSession) -> list[dict]:
    uc = get_use_case(session, principal.tenant_id, use_case_id)
    rows = session.exec(
        select(UseCaseVersion).where(UseCaseVersion.use_case_id == uc.id).order_by(UseCaseVersion.version.desc())
    ).all()
    return [version_out(v) for v in rows]


@router.get("/{use_case_id}/versions/{version}")
def version_detail(use_case_id: int, version: int, principal: AdminPrincipal, session: DbSession) -> dict:
    uc = get_use_case(session, principal.tenant_id, use_case_id)
    return version_out(get_version(session, uc.id, version), with_config=True)


@router.post("/{use_case_id}/dry-run", summary="Probelauf: Mail auswerten, nichts speichern oder zustellen")
async def dry_run(use_case_id: int, body: DryRunRequest, principal: ReviewerPrincipal, session: DbSession) -> dict:
    check_email_size(body.text)
    ratelimit.hit("dry-run", f"user:{principal.user_id}", settings.rate_limit_dry_run_per_minute)
    uc = get_use_case(session, principal.tenant_id, use_case_id)
    try:
        config = (
            validate_config(body.config)
            if body.config is not None
            else load_config(session, uc.id, uc.current_version)
        )
    except ValidationError as exc:
        raise _validation_error(exc) from exc
    model_id = body.model_id or config.default_model or settings.llm_default_model
    try:
        model = model_access.require(principal.tenant, model_id)
    except KeyError as exc:
        raise HTTPException(404, str(exc)) from exc
    except model_access.ModelNotAllowed as exc:
        raise HTTPException(403, {"code": "model_not_allowed", "message": str(exc)}) from exc
    email = EmailInput(text=body.text, subject=body.subject, sender_email=body.sender_email,
                       sender_name=body.sender_name)
    try:
        analysis = await analyze(
            model, config, email, use_case={"id": uc.id, "slug": uc.slug, "name": uc.name},
            source="dry_run", forced_category=body.category,
        )
    except LLMError as exc:
        raise HTTPException(502, "Sprachmodell nicht erreichbar oder Antwort unbrauchbar") from exc
    result = analysis.to_result_json()
    cat = config.category(analysis.category)
    return {
        "model_id": model.model_id,
        "result": result,
        "payload": analysis.payload,
        "mapping_error": analysis.mapping_error,
        "needs_review": analysis.needs_review,
        "threshold": config.threshold_for(analysis.category),
        "connector_ids": cat.connector_ids if cat else [],
        "usage": analysis.usage,
        "mapping_context": {
            "summary": analysis.summary, "category": analysis.category, "category_label": analysis.category_label,
            "priority": analysis.priority, "confidence": analysis.confidence, "fields": analysis.values(),
            "field_confidence": {k: asdict(v)["confidence"] for k, v in analysis.fields.items()},
            "missing_fields": analysis.missing_fields, "job": {"id": None, "source": "dry_run"},
            "use_case": {"id": uc.id, "slug": uc.slug, "name": uc.name},
            "email": {"subject": body.subject, "sender_email": body.sender_email,
                      "sender_name": body.sender_name, "message_id": None, "received_at": None, "text": body.text},
        },
    }


@router.get("/{use_case_id}/samples", summary="Beispielmails für den Playground")
def samples(use_case_id: int, principal: ReviewerPrincipal, session: DbSession) -> list[dict]:
    from ..demo.samples import public_samples

    uc = get_use_case(session, principal.tenant_id, use_case_id)
    return public_samples(uc.slug)


@router.get("/{use_case_id}/stats", summary="Status und Korrekturquote pro Feld")
def stats(use_case_id: int, principal: ReviewerPrincipal, session: DbSession) -> dict:
    uc = get_use_case(session, principal.tenant_id, use_case_id)
    jobs = session.exec(select(Job).where(Job.use_case_id == uc.id)).all()
    by_status = Counter(j.status.value for j in jobs)
    by_category = Counter(j.category or "–" for j in jobs)
    reviewed = [j for j in jobs if j.reviewed_at]
    corrections = session.exec(select(Correction).where(Correction.use_case_id == uc.id)).all()
    per_field = Counter((c.category or "–", c.field) for c in corrections)
    confidences = [j.confidence for j in jobs if j.confidence is not None]
    return {
        "total": len(jobs),
        "by_status": dict(by_status),
        "by_category": dict(by_category),
        "reviewed": len(reviewed),
        "automation_rate": round(
            sum(1 for j in jobs if j.status.value == "delivered" and not j.reviewed_at) / len(jobs), 3
        ) if jobs else None,
        "avg_confidence": round(sum(confidences) / len(confidences), 3) if confidences else None,
        "corrections": [
            {"category": cat, "field": name, "count": count,
             "rate": round(count / len(reviewed), 3) if reviewed else None}
            for (cat, name), count in per_field.most_common()
        ],
    }
