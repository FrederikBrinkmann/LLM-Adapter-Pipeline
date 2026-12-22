"""Sitzungen widerrufen, Superadmin nach sub, Einladungen nur mit bestätigter E-Mail-Adresse."""
from __future__ import annotations

import pytest
import respx
from sqlmodel import select

from backend.app.config import settings
from backend.app.db import Role, Tenant, User, get_session
from backend.app.routes.members import create_invite

from .oidc_helpers import CSRF, FakeIdP, configure, login


@pytest.fixture
def idp(monkeypatch):
    configure(monkeypatch)
    fake = FakeIdP()
    with respx.mock(assert_all_called=False) as router:
        fake.install(router)
        yield fake


def _token(link: str) -> str:
    return link.rsplit("#", 1)[1]


def test_logout_invalidates_copied_cookies(client, idp):
    login(client, idp)
    stolen = client.cookies.get(settings.session_cookie_name)
    assert client.get("/auth/me").status_code == 200
    assert client.post("/auth/logout", headers=CSRF).status_code == 200
    client.cookies.clear()
    client.cookies.set(settings.session_cookie_name, stolen)
    assert client.get("/auth/me").status_code == 401
    login(client, idp)  # neue Anmeldung bekommt die neue Epoche
    assert client.get("/auth/me").status_code == 200


def test_preferred_username_is_never_the_email(client, idp):
    idp.claims = {"email": None, "preferred_username": "chef@example.org", "sub": "kc-x"}
    login(client, idp)
    with get_session() as session:
        user = session.exec(select(User).where(User.subject == "kc-x")).one()
    assert user.email == "" and user.email_verified is False


def test_invite_needs_verified_email(client, seeded, idp):
    login(client, idp)  # email_verified=False wie bei Selbstregistrierung ohne Mailversand
    client.post("/auth/accept-terms", json={"version": settings.terms_version}, headers=CSRF)
    with get_session() as session:
        _, link = create_invite(session, session.get(Tenant, seeded.tenant_id), "kunde@example.org", Role.REVIEWER,
                                None)
    token = _token(link)
    info = client.post("/invites/lookup", json={"token": token}, headers=CSRF).json()
    assert info["email_matches"] is True and info["email_verified"] is False
    denied = client.post("/invites/accept", json={"token": token}, headers=CSRF)
    assert denied.status_code == 403 and denied.json()["detail"]["code"] == "email_unverified"
    assert "Google" in denied.json()["detail"]["message"]

    idp.claims = {"email_verified": True}  # z. B. Anmeldung mit Google
    login(client, idp)
    assert client.post("/invites/accept", json={"token": token}, headers=CSRF).status_code == 200


def test_staff_allowlist_uses_subject(client, idp, monkeypatch):
    monkeypatch.setattr(settings, "superadmin_staff_subjects", ["staff-ok"])
    monkeypatch.setattr(settings, "superadmin_staff_usernames", [])
    idp.claims = {"preferred_username": "mbrucker", "sub": "staff-fremd"}
    assert "kein-zugang" in login(client, idp, "staff").headers["location"]
    idp.claims = {"preferred_username": "wer-auch-immer", "sub": "staff-ok"}
    login(client, idp, "staff")
    assert client.get("/tenants").status_code == 200

    # Beide Listen gesetzt: beide müssen passen
    monkeypatch.setattr(settings, "superadmin_staff_usernames", ["mbrucker"])
    assert client.get("/tenants").status_code == 401  # auch die laufende Sitzung
    assert "kein-zugang" in login(client, idp, "staff").headers["location"]
    idp.claims = {"preferred_username": "mbrucker", "sub": "staff-ok"}
    login(client, idp, "staff")
    assert client.get("/tenants").status_code == 200


def test_allowlist_is_checked_on_every_request(client, idp, monkeypatch):
    monkeypatch.setattr(settings, "superadmin_staff_subjects", ["staff-1"])
    idp.claims = {"preferred_username": "mbrucker", "sub": "staff-1"}
    login(client, idp, "staff")
    assert client.get("/tenants").status_code == 200
    monkeypatch.setattr(settings, "superadmin_staff_subjects", ["jemand-anders"])
    assert client.get("/tenants").status_code == 401  # ohne neue Anmeldung


def test_deactivating_a_tenant_ends_member_sessions(client, seeded, superadmin_headers):
    from .helpers import add_member, bearer, make_user, new_tenant

    tenant = new_tenant("kunde-x")
    member = make_user("mitglied@example.org")
    add_member(member, tenant.id, Role.REVIEWER)
    headers = bearer(member, "kunde-x")
    assert client.get("/auth/me", headers=headers).status_code == 200
    assert client.patch(f"/tenants/{tenant.id}", json={"active": False}, headers=superadmin_headers).status_code == 200
    assert client.get("/auth/me", headers=headers).status_code == 401
    with get_session() as session:
        assert session.get(User, member.id).session_epoch == 1


def test_compose_passes_the_staff_allowlists():
    from pathlib import Path

    compose = (Path(__file__).resolve().parent.parent / "docker-compose.yml").read_text()
    for name in ("LLM_PIPELINE_SUPERADMIN_STAFF_SUBJECTS", "LLM_PIPELINE_SUPERADMIN_STAFF_USERNAMES"):
        assert f"{name}: ${{{name}:-[]}}" in compose, name
