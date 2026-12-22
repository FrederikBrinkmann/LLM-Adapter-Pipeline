"""Mitgliedschaften, Mandantentrennung, Einladungen, Konto löschen, Demo-Zielsystem."""
from __future__ import annotations

from datetime import timedelta

import httpx
import respx
from sqlmodel import select

from backend.app.config import settings
from backend.app.db import (
    AuditLog,
    Invite,
    Job,
    Membership,
    Role,
    Tenant,
    UseCase,
    User,
    get_session,
    utcnow,
)
from backend.app.demo.samples import SAMPLES
from backend.app.security import hash_token
from backend.app.services.tenants import create_sandbox

from .helpers import add_member, bearer, make_user, new_tenant, tenant_by_slug

DEMO = "http://demo-target.test"


# Mitgliedschaften und Mandantenwahl ------------------------------------------------------
def test_user_in_several_tenants_switches_with_header(client, seeded):
    other = new_tenant("andere")
    user = make_user("multi@example.org")
    add_member(user, seeded.tenant_id, Role.REVIEWER)
    add_member(user, other.id, Role.ADMIN)

    me = client.get("/auth/me", headers=bearer(user)).json()
    assert {t["slug"]: t["role"] for t in me["tenants"]} == {"demo": "reviewer", "andere": "admin"}
    # Rolle gilt je Mandant
    assert client.get("/api-keys", headers=bearer(user, "demo")).status_code == 403
    assert client.get("/api-keys", headers=bearer(user, "andere")).status_code == 200
    assert len(client.get("/usecases", headers=bearer(user, "demo")).json()) == 3
    assert client.get("/usecases", headers=bearer(user, "andere")).json() == []

    # Fremder Mandant: 403 für Daten, /auth/me fällt auf einen erlaubten zurück
    stranger = new_tenant("fremd")
    response = client.get("/usecases", headers=bearer(user, "fremd"))
    assert response.status_code == 403 and response.json()["detail"]["code"] == "tenant_forbidden"
    assert client.get("/usecases", headers=bearer(user, str(stranger.id))).status_code == 403
    assert client.get("/auth/me", headers=bearer(user, "fremd")).json()["current_tenant"]["slug"] in ("demo", "andere")


def test_user_without_membership_sees_nothing(client, seeded):
    loner = make_user("allein@example.org")
    me = client.get("/auth/me", headers=bearer(loner)).json()
    assert me["tenants"] == [] and me["current_tenant"] is None
    assert client.get("/usecases", headers=bearer(loner)).status_code == 403
    assert client.get("/usecases", headers=bearer(loner, "demo")).status_code == 403


def test_jobs_are_isolated_between_tenants(client, seeded, admin_headers):
    other = new_tenant("zweite")
    outsider = make_user("aussen@example.org")
    add_member(outsider, other.id, Role.ADMIN)
    body = {"use_case": "kundenservice", "text": SAMPLES["kundenservice"][0]["text"]}
    job_id = client.post("/ingest", json=body, headers=admin_headers).json()["job_id"]
    assert client.get(f"/jobs/{job_id}", headers=bearer(outsider)).status_code == 404
    assert client.get("/jobs", headers=bearer(outsider)).json()["items"] == []
    assert client.get("/review", headers=bearer(outsider)).json() == []


# Mitglieder ------------------------------------------------------------------------------
def test_members_roles_and_last_admin(client, seeded, admin_headers):
    tenant = tenant_by_slug("demo")
    reviewer = make_user("pruefer@example.org")
    add_member(reviewer, tenant.id, Role.REVIEWER)
    members = client.get("/members", headers=admin_headers).json()
    assert sorted(m["email"] for m in members) == ["demo@inbound.local", "pruefer@example.org"]
    assert client.get("/members", headers=bearer(reviewer)).status_code == 403

    with get_session() as session:
        admin_id = session.exec(select(User).where(User.email == "demo@inbound.local")).one().id
    assert client.patch(f"/members/{admin_id}", json={"role": "reviewer"}, headers=admin_headers).status_code == 409
    assert client.delete(f"/members/{admin_id}", headers=admin_headers).status_code == 409
    assert client.patch(f"/members/{reviewer.id}", json={"role": "superadmin"}, headers=admin_headers).status_code == 422
    assert client.patch(f"/members/{reviewer.id}", json={"role": "admin"}, headers=admin_headers).json()["role"] == "admin"
    # Jetzt gibt es zwei Admins: einer darf gehen
    assert client.patch(f"/members/{admin_id}", json={"role": "reviewer"}, headers=admin_headers).status_code == 200
    assert client.delete(f"/members/{admin_id}", headers=bearer(reviewer)).status_code == 200
    # Rollenwechsel und Entfernen beenden die Sitzungen des Betroffenen
    assert client.get("/usecases", headers=admin_headers).status_code == 401
    with get_session() as session:
        assert session.get(User, admin_id).session_epoch == 2


# Einladungen -----------------------------------------------------------------------------
def _invite(client, headers, email="neu@example.org", role="reviewer"):
    response = client.post("/invites", json={"email": email, "role": role}, headers=headers)
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["link"].startswith(settings.public_base + "/einladung/")
    return data, data["link"].rsplit("/", 1)[1]


def test_invite_accept_once(client, seeded, admin_headers):
    data, token = _invite(client, admin_headers, email="Neu@Example.org")
    with get_session() as session:
        stored = session.get(Invite, data["id"])
        assert stored.token_hash == hash_token(token) and token not in stored.token_hash
        assert stored.email == "neu@example.org"
    invitee = make_user("NEU@example.ORG")
    info = client.post("/invites/lookup", json={"token": token}, headers=bearer(invitee)).json()
    assert info["email_matches"] is True and info["role"] == "reviewer" and info["tenant_name"] == "Demo GmbH"
    accepted = client.post("/invites/accept", json={"token": token}, headers=bearer(invitee))
    assert accepted.status_code == 200, accepted.text
    assert accepted.json()["tenant"]["slug"] == "demo"
    assert len(client.get("/usecases", headers=bearer(invitee, "demo")).json()) == 3
    again = client.post("/invites/accept", json={"token": token}, headers=bearer(invitee))
    assert again.status_code == 410 and again.json()["detail"]["code"] == "invite_used"
    statuses = {i["id"]: i["status"] for i in client.get("/invites", headers=admin_headers).json()}
    assert statuses[data["id"]] == "accepted"
    client.cookies.clear()  # Sitzungs-Cookie aus dem Login der Fixture
    assert client.post("/invites/accept", json={"token": token}).status_code == 401  # nur angemeldet


def test_invite_requires_matching_email(client, seeded, admin_headers):
    _, token = _invite(client, admin_headers)
    other = make_user("jemand@example.org")
    assert client.post("/invites/lookup", json={"token": token}, headers=bearer(other)).json()["email_matches"] is False
    response = client.post("/invites/accept", json={"token": token}, headers=bearer(other))
    assert response.status_code == 403 and response.json()["detail"]["code"] == "invite_email_mismatch"
    with get_session() as session:
        assert session.exec(select(Membership).where(Membership.user_id == other.id)).first() is None
    wrong = client.post("/invites/accept", json={"token": "x" * 43}, headers=bearer(other))
    assert wrong.status_code == 404


def test_invite_expiry_and_revoke(client, seeded, admin_headers):
    data, token = _invite(client, admin_headers)
    with get_session() as session:
        invite = session.get(Invite, data["id"])
        invite.expires_at = utcnow() - timedelta(minutes=1)
        session.add(invite)
        session.commit()
    invitee = make_user("neu@example.org")
    expired = client.post("/invites/accept", json={"token": token}, headers=bearer(invitee))
    assert expired.status_code == 410 and expired.json()["detail"]["code"] == "invite_expired"

    data, token = _invite(client, admin_headers)
    assert client.delete(f"/invites/{data['id']}", headers=admin_headers).json()["status"] == "revoked"
    revoked = client.post("/invites/accept", json={"token": token}, headers=bearer(invitee))
    assert revoked.status_code == 410 and revoked.json()["detail"]["code"] == "invite_revoked"
    # Fremde Mandanten können die Einladung nicht zurückziehen
    other = new_tenant("x-firma")
    boss = make_user("boss@example.org")
    add_member(boss, other.id, Role.ADMIN)
    data, _ = _invite(client, admin_headers)
    assert client.delete(f"/invites/{data['id']}", headers=bearer(boss)).status_code == 404


def test_invite_limits(client, seeded, admin_headers, monkeypatch):
    monkeypatch.setattr(settings, "max_pending_invites", 2)
    _invite(client, admin_headers, "a@example.org")
    _invite(client, admin_headers, "b@example.org")
    third = client.post("/invites", json={"email": "c@example.org"}, headers=admin_headers)
    assert third.status_code == 409 and third.json()["detail"]["code"] == "quota_exceeded"
    monkeypatch.setattr(settings, "max_pending_invites", 20)
    monkeypatch.setattr(settings, "max_members", 1)  # der Demo-Admin ist schon Mitglied
    assert client.post("/invites", json={"email": "d@example.org"}, headers=admin_headers).status_code == 409


def test_reviewer_cannot_invite(client, seeded):
    reviewer = make_user("r@example.org")
    add_member(reviewer, seeded.tenant_id, Role.REVIEWER)
    assert client.post("/invites", json={"email": "x@example.org"}, headers=bearer(reviewer)).status_code == 403


# Konto löschen ---------------------------------------------------------------------------
@respx.mock
def test_account_deletion(client, seeded):
    cleared = respx.delete(f"{DEMO}/records").mock(return_value=httpx.Response(200, json={"deleted": 1}))
    user = make_user("weg@example.org", name="Wanda Weg")
    partner = make_user("partner@example.org")
    with get_session() as session:
        own = create_sandbox(session, session.get(User, user.id))
        shared = create_sandbox(session, session.get(User, partner.id))
        own_id, own_ns, shared_id = own.id, own.demo_namespace, shared.id
    add_member(user, shared_id, Role.ADMIN)  # zweiter Admin in der Sandbox des Partners
    add_member(user, seeded.tenant_id, Role.REVIEWER)
    headers = bearer(user, str(own_id))
    job_id = client.post("/ingest", json={"use_case": "kundenservice", "text": "Hallo"}, headers=headers).json()["job_id"]

    overview = client.get("/account", headers=headers).json()
    flags = {t["id"]: t["deleted_with_account"] for t in overview["tenants"]}
    assert flags == {own_id: True, shared_id: False, seeded.tenant_id: False}
    assert overview["keycloak_account_url"].endswith("/realms/kunden/account")

    assert client.request("DELETE", "/account", json={"confirm": "nein"}, headers=headers).status_code == 422
    response = client.request("DELETE", "/account", json={"confirm": "LÖSCHEN"}, headers=headers)
    assert response.status_code == 200, response.text
    assert response.json()["redirect"].startswith(settings.public_base)
    assert cleared.called and cleared.calls.last.request.url.params["tenant"] == own_ns

    with get_session() as session:
        assert session.get(User, user.id) is None
        assert session.get(Tenant, own_id) is None
        assert session.get(Job, job_id) is None
        assert session.exec(select(UseCase).where(UseCase.tenant_id == own_id)).first() is None
        assert session.get(Tenant, shared_id) is not None  # anderer Admin bleibt
        assert session.get(Tenant, seeded.tenant_id) is not None
        assert session.exec(select(Membership).where(Membership.user_id == user.id)).first() is None
        assert all(a.actor != "weg@example.org" for a in session.exec(select(AuditLog)).all())
    assert client.get("/auth/me", headers=headers).status_code == 401


# Demo-Zielsystem -------------------------------------------------------------------------
@respx.mock
def test_demo_target_only_shows_own_tenants(client, seeded, admin_headers, superadmin_headers, monkeypatch):
    monkeypatch.setattr(settings, "demo_target_token", "ziel-token")
    demo = tenant_by_slug("demo")
    with get_session() as session:
        from backend.app.services.tenants import demo_namespace

        namespace = demo_namespace(session, session.get(Tenant, demo.id))
    record = {"id": 1, "tenant": namespace, "collection": "tickets", "status": "neu", "idempotency_key": "k",
              "data": {"a": 1}, "notes": [], "created_at": "x", "updated_at": "x"}
    listing = respx.get(f"{DEMO}/collections").mock(return_value=httpx.Response(200, json=[{"name": "tickets", "count": 1}]))
    records = respx.get(f"{DEMO}/collections/tickets/records").mock(return_value=httpx.Response(200, json=[record]))
    patched = respx.patch(f"{DEMO}/collections/tickets/records/1").mock(return_value=httpx.Response(200, json=record))
    cleared = respx.delete(f"{DEMO}/records").mock(return_value=httpx.Response(200, json={"deleted": 1}))

    client.cookies.clear()  # anonym: ohne Sitzungs-Cookie
    assert client.get("/demo-target/collections", params={"tenant": "demo"}).status_code == 401
    ok = client.get("/demo-target/collections", params={"tenant": "demo"}, headers=admin_headers)
    assert ok.status_code == 200 and ok.json() == [{"name": "tickets", "count": 1}]
    sent = listing.calls.last.request
    assert sent.url.params["tenant"] == namespace and sent.headers["Authorization"] == "Bearer ziel-token"

    rows = client.get("/demo-target/collections/tickets/records", params={"tenant": "demo"}, headers=admin_headers).json()
    assert rows[0]["tenant"] == "demo" and "idempotency_key" not in rows[0]
    assert records.calls.last.request.url.params["tenant"] == namespace

    outsider_tenant = new_tenant("draussen")
    outsider = make_user("o@example.org")
    add_member(outsider, outsider_tenant.id, Role.ADMIN)
    denied = client.get("/demo-target/collections", params={"tenant": "demo"}, headers=bearer(outsider))
    assert denied.status_code == 403
    assert client.patch("/demo-target/collections/tickets/records/1", params={"tenant": "demo"},
                        json={"status": "erledigt"}, headers=bearer(outsider)).status_code == 403
    assert listing.call_count == 1  # nichts weitergereicht

    reviewer = make_user("rev@example.org")
    add_member(reviewer, demo.id, Role.REVIEWER)
    assert client.patch("/demo-target/collections/tickets/records/1", params={"tenant": "demo"},
                        json={"status": "erledigt"}, headers=bearer(reviewer)).status_code == 200
    assert patched.calls.last.request.url.params["tenant"] == namespace
    assert client.delete("/demo-target/records", params={"tenant": "demo"}, headers=bearer(reviewer)).status_code == 403
    assert client.delete("/demo-target/records", params={"tenant": "demo"}, headers=admin_headers).status_code == 200
    assert cleared.calls.last.request.url.params["tenant"] == namespace

    # Superadmin sieht jeden Mandanten
    assert client.get("/demo-target/collections", params={"tenant": "draussen"},
                      headers=superadmin_headers).status_code == 200
    assert listing.calls.last.request.url.params["tenant"] == "ns_draussen"


def test_ticket_service_requires_token_and_tenant(tmp_path, monkeypatch):
    import importlib

    monkeypatch.setenv("DEMO_TARGET_TOKEN", "t0k3n")
    monkeypatch.setenv("DEMO_TARGET_DB", str(tmp_path / "store.sqlite3"))
    monkeypatch.delenv("DEMO_TARGET_DATA", raising=False)
    import ticket_service.main as target

    target.reset_store()
    target = importlib.reload(target)
    from fastapi.testclient import TestClient

    auth = {"Authorization": "Bearer t0k3n"}
    with TestClient(target.app) as api:
        assert api.get("/health").status_code == 200
        assert api.get("/collections", params={"tenant": "ns_a"}).status_code == 401
        assert api.get("/collections", headers=auth).status_code == 422  # tenant ist Pflicht
        created = api.post("/collections/tickets/records", json={"x": 1}, headers={**auth, "X-Tenant": "ns_a"})
        assert created.status_code == 201
        rid = created.json()["id"]
        assert api.post("/collections/tickets/records", json={"x": 1}, headers=auth).status_code == 400
        assert api.get("/collections", params={"tenant": "ns_b"}, headers=auth).json() == []
        assert api.patch(f"/collections/tickets/records/{rid}", params={"tenant": "ns_b"}, json={"status": "erledigt"},
                         headers=auth).status_code == 404
        assert api.patch(f"/collections/tickets/records/{rid}", params={"tenant": "ns_a"}, json={"status": "erledigt"},
                         headers=auth).status_code == 200
        assert api.delete("/records", headers=auth).status_code == 422
        # Aufbewahrung: alte Datensätze verschwinden
        store = target.get_store()
        store.db.execute("UPDATE records SET created_at = ?", ((utcnow() - timedelta(days=31)).isoformat(),))
        assert store.prune() == 1
    target.reset_store()
    monkeypatch.delenv("DEMO_TARGET_TOKEN")
    importlib.reload(target)


# Inhaber einer Sandbox ---------------------------------------------------------------------
def test_sandbox_owner_cannot_be_demoted_or_removed_by_others(client, seeded):
    owner = make_user("inhaber@example.org")
    sandbox = new_tenant("sandbox-inhaber", sandbox=True, owner=owner)
    add_member(owner, sandbox.id, Role.ADMIN)
    other = make_user("mitadmin@example.org")
    add_member(other, sandbox.id, Role.ADMIN)
    as_other = bearer(other, "sandbox-inhaber")
    response = client.patch(f"/members/{owner.id}", json={"role": "reviewer"}, headers=as_other)
    assert response.status_code == 403 and response.json()["detail"]["code"] == "owner_protected"
    assert client.delete(f"/members/{owner.id}", headers=as_other).status_code == 403
    # Der Inhaber selbst darf die Admin-Rolle abgeben, solange es einen anderen Admin gibt
    response = client.patch(f"/members/{owner.id}", json={"role": "reviewer"}, headers=bearer(owner, "sandbox-inhaber"))
    assert response.status_code == 200
    # und der andere Admin kann ihn danach nicht entfernen
    assert client.delete(f"/members/{owner.id}", headers=bearer(other, "sandbox-inhaber")).status_code == 403
    assert client.delete(f"/members/{other.id}", headers=bearer(other, "sandbox-inhaber")).status_code == 409


def test_member_changes_lock_the_tenant_row():
    from sqlalchemy.dialects import postgresql

    from backend.app.services.tenants import tenant_lock_statement

    assert "FOR UPDATE" in str(tenant_lock_statement(1).compile(dialect=postgresql.dialect()))
