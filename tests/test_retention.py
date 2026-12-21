"""Aufbewahrungsfristen."""
from __future__ import annotations

from datetime import timedelta

import httpx
import respx
from sqlmodel import select

from backend.app.config import settings
from backend.app.db import (
    AuditLog,
    Correction,
    Delivery,
    Invite,
    Job,
    Role,
    Tenant,
    User,
    get_session,
    utcnow,
)
from backend.app.services.retention import run_retention
from backend.app.services.tenants import create_sandbox

from .helpers import add_member, make_user

DEMO = "http://demo-target.test"


def _age(model, row_id: int, days: int, column: str = "created_at") -> None:
    with get_session() as session:
        row = session.get(model, row_id)
        setattr(row, column, utcnow() - timedelta(days=days))
        session.add(row)
        session.commit()


def test_old_jobs_and_their_data_are_deleted(client, admin_headers):
    old = client.post("/ingest", headers=admin_headers, json={"use_case": "kundenservice", "text": "alt"}).json()["job_id"]
    new = client.post("/ingest", headers=admin_headers, json={"use_case": "kundenservice", "text": "neu"}).json()["job_id"]
    with get_session() as session:
        job = session.get(Job, old)
        session.add(Delivery(tenant_id=job.tenant_id, job_id=old, connector_id=1, idempotency_key="k"))
        session.add(Correction(tenant_id=job.tenant_id, job_id=old, use_case_id=job.use_case_id, field="f"))
        session.commit()
    _age(Job, old, settings.retention_job_days + 1)
    _age(Job, new, settings.retention_job_days - 1)
    with get_session() as session:
        result = run_retention(session, clear_target=False)
        assert result.jobs == 1
        assert session.get(Job, old) is None and session.get(Job, new) is not None
        assert session.exec(select(Delivery).where(Delivery.job_id == old)).first() is None
        assert session.exec(select(Correction).where(Correction.job_id == old)).first() is None


def test_audit_entries_and_expired_invites(client, admin_headers, seeded):
    with get_session() as session:
        old = AuditLog(action="x.old", created_at=utcnow() - timedelta(days=settings.retention_audit_days + 1))
        recent = AuditLog(action="x.recent", created_at=utcnow() - timedelta(days=settings.retention_audit_days - 1))
        expired = Invite(tenant_id=seeded.tenant_id, email="a@b.c", token_hash="h1", expires_at=utcnow() - timedelta(hours=1))
        pending = Invite(tenant_id=seeded.tenant_id, email="a@b.c", token_hash="h2", expires_at=utcnow() + timedelta(days=1))
        session.add_all([old, recent, expired, pending])
        session.commit()
        result = run_retention(session, clear_target=False)
        actions = {a.action for a in session.exec(select(AuditLog)).all()}
        assert "x.old" not in actions and "x.recent" in actions
        assert result.invites == 1
        assert [i.token_hash for i in session.exec(select(Invite)).all()] == ["h2"]


@respx.mock
def test_inactive_sandboxes_are_deleted_superadmin_tenants_kept(seeded):
    cleared = respx.delete(f"{DEMO}/records").mock(return_value=httpx.Response(200, json={"deleted": 0}))
    days = settings.retention_sandbox_inactive_days
    idle = make_user("idle@example.org", issuer=settings.oidc_kunden_issuer, sub="idle")
    active = make_user("active@example.org", issuer=settings.oidc_kunden_issuer, sub="active")
    with get_session() as session:
        idle_box = create_sandbox(session, session.get(User, idle.id))
        active_box = create_sandbox(session, session.get(User, active.id))
        idle_id, idle_ns, active_id = idle_box.id, idle_box.demo_namespace, active_box.id
    add_member(idle, seeded.tenant_id, Role.REVIEWER)  # Mitglied in einem Superadmin-Mandanten
    _age(User, idle.id, days + 1, "last_login_at")
    _age(User, idle.id, days + 5)
    _age(User, active.id, days - 1, "last_login_at")
    # Der Demo-Mandant (kein Sandbox) bleibt, auch wenn sich dort lange niemand angemeldet hat
    with get_session() as session:
        for user in session.exec(select(User).where(User.issuer == None)).all():  # noqa: E711
            user.last_login_at = utcnow() - timedelta(days=days * 3)
            session.add(user)
        session.commit()
        result = run_retention(session)
        assert result.sandboxes == 1
        assert session.get(Tenant, idle_id) is None
        assert session.get(Tenant, active_id) is not None
        assert session.get(Tenant, seeded.tenant_id) is not None
        # idle ist noch Mitglied im Demo-Mandanten und bleibt deshalb
        assert session.get(User, idle.id) is not None
    assert cleared.calls.last.request.url.params["tenant"] == idle_ns


def test_stale_customers_without_tenant_are_deleted(seeded):
    days = settings.retention_sandbox_inactive_days
    stale = make_user("stale@example.org", issuer=settings.oidc_kunden_issuer, sub="stale")
    fresh = make_user("fresh@example.org", issuer=settings.oidc_kunden_issuer, sub="fresh")
    staff = make_user("team@raum5.test", issuer=settings.oidc_staff_issuer, sub="team", superadmin=True)
    for user in (stale, staff):
        _age(User, user.id, days + 1)
        _age(User, user.id, days + 1, "last_login_at")
    with get_session() as session:
        result = run_retention(session, clear_target=False)
        assert result.users == 1
        assert session.get(User, stale.id) is None
        assert session.get(User, fresh.id) is not None and session.get(User, staff.id) is not None
