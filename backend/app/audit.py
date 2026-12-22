from __future__ import annotations

from typing import Any

from sqlmodel import Session

from .db import AuditLog


def audit(
    session: Session,
    action: str,
    *,
    tenant_id: int | None = None,
    user_id: int | None = None,
    actor: str = "system",
    target_type: str | None = None,
    target_id: Any = None,
    details: dict[str, Any] | None = None,
    commit: bool = True,
) -> None:
    """Schreibt einen Eintrag ins Protokoll. Inhalte von Mails gehören nicht in details."""
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            user_id=user_id,
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            details=details or {},
        )
    )
    if commit:
        session.commit()


def audit_principal(session: Session, principal: Any, action: str, **kwargs: Any) -> None:
    tenant = getattr(principal, "tenant", None)
    audit(
        session,
        action,
        tenant_id=kwargs.pop("tenant_id", tenant.id if tenant else None),
        user_id=principal.user_id,
        actor=principal.actor,
        **kwargs,
    )


__all__ = ["audit", "audit_principal"]
