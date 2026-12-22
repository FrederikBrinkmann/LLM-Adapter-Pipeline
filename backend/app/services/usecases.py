from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy import delete
from sqlmodel import Session, select

from ..config import settings
from ..db import Connector, Job, UseCase, UseCaseVersion, utcnow
from ..usecases.config import UseCaseConfig, validate_config


def slugify(text: str) -> str:
    text = text.lower()
    for src, dst in (("ä", "ae"), ("ö", "oe"), ("ü", "ue"), ("ß", "ss")):
        text = text.replace(src, dst)
    return re.sub(r"[^a-z0-9]+", "-", text).strip("-")[:60] or "use-case"


def get_use_case(session: Session, tenant_id: int, use_case_id: int) -> UseCase:
    use_case = session.get(UseCase, use_case_id)
    if use_case is None or use_case.tenant_id != tenant_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Use-Case nicht gefunden")
    return use_case


def find_use_case(session: Session, tenant_id: int, ref: str | int) -> UseCase:
    if isinstance(ref, int) or str(ref).isdigit():
        return get_use_case(session, tenant_id, int(ref))
    use_case = session.exec(select(UseCase).where(UseCase.tenant_id == tenant_id, UseCase.slug == ref)).first()
    if use_case is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Use-Case '{ref}' nicht gefunden")
    return use_case


def get_version(session: Session, use_case_id: int, version: int) -> UseCaseVersion:
    row = session.exec(
        select(UseCaseVersion).where(UseCaseVersion.use_case_id == use_case_id, UseCaseVersion.version == version)
    ).first()
    if row is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, f"Version {version} nicht gefunden")
    return row


def load_config(session: Session, use_case_id: int, version: int) -> UseCaseConfig:
    return UseCaseConfig.model_validate(get_version(session, use_case_id, version).config)


def check_connectors(session: Session, tenant_id: int, config: UseCaseConfig) -> None:
    for cid in config.connector_ids():
        connector = session.get(Connector, cid)
        if connector is None or connector.tenant_id != tenant_id:
            raise HTTPException(422, f"Konnektor {cid} gehört nicht zu diesem Mandanten")


def save_version(
    session: Session,
    use_case: UseCase,
    config_data: dict[str, Any],
    *,
    user_id: int | None,
    note: str = "",
    first: bool = False,
) -> UseCaseVersion:
    config = validate_config(config_data)
    check_connectors(session, use_case.tenant_id, config)
    version = 1 if first else use_case.current_version + 1
    row = UseCaseVersion(
        use_case_id=use_case.id,
        version=version,
        config=config.model_dump(mode="json"),
        note=note,
        created_by=user_id,
    )
    use_case.current_version = version
    use_case.updated_at = utcnow()
    session.add(row)
    session.add(use_case)
    session.commit()
    session.refresh(row)
    prune_versions(session, use_case)
    return row


def prune_versions(session: Session, use_case: UseCase) -> int:
    """Behält die letzten LLM_PIPELINE_MAX_USE_CASE_VERSIONS Versionen und alle, auf die Vorgänge verweisen."""
    keep = settings.max_use_case_versions
    if keep <= 0:
        return 0
    old = session.exec(
        select(UseCaseVersion.id, UseCaseVersion.version)
        .where(UseCaseVersion.use_case_id == use_case.id)
        .order_by(UseCaseVersion.version.desc())
        .offset(keep)
    ).all()
    if not old:
        return 0
    used = set(session.exec(select(Job.use_case_version).where(Job.use_case_id == use_case.id).distinct()).all())
    ids = [vid for vid, version in old if version not in used and version != use_case.current_version]
    if ids:
        session.exec(delete(UseCaseVersion).where(UseCaseVersion.id.in_(ids)))  # type: ignore[call-overload]
        session.commit()
    return len(ids)


__all__ = [
    "check_connectors",
    "find_use_case",
    "get_use_case",
    "get_version",
    "load_config",
    "prune_versions",
    "save_version",
    "slugify",
]
