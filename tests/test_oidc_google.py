"""Kunden-Realm: über Google verknüpfte Konten erhalten keinen Zugang (Mitarbeiter-Realm unberührt)."""
from __future__ import annotations

from urllib.parse import parse_qs, urlsplit

from sqlmodel import select

from backend.app.config import settings
from backend.app.db import AuditLog, Tenant, User, get_session

from .oidc_helpers import login


def _fehler(response) -> str | None:
    assert response.status_code == 303, response.text
    return parse_qs(urlsplit(response.headers["location"]).query).get("fehler", [None])[0]


def _users() -> list[User]:
    with get_session() as session:
        return session.exec(select(User)).all()


def test_google_login_is_denied_without_account_or_session(client, idp):
    idp.claims = {"identity_provider": "google", "email": "kim@gmail.example"}
    response = login(client, idp)
    assert _fehler(response) == "google"
    assert response.cookies.get(settings.session_cookie_name) is None
    assert _users() == []
    with get_session() as session:
        assert session.exec(select(Tenant).where(Tenant.is_sandbox == True)).all() == []  # noqa: E712
        entry = session.exec(select(AuditLog).where(AuditLog.action == "login_denied")).one()
    assert entry.details["reason"] == "google" and len(entry.details["subject_sha256"]) == 16
    assert "kim@gmail.example" not in str(entry.details) and "kim@gmail.example" not in entry.actor


def test_google_role_is_denied_even_with_password_login(client, idp):
    idp.claims = {"raum5_rollen": ["offline_access", "google-konto"]}
    assert _fehler(login(client, idp)) == "google"
    assert _users() == []


def test_existing_google_linked_account_loses_its_sessions(client, idp):
    assert login(client, idp).status_code == 303  # erst mit Passwort angemeldet
    [user] = _users()
    epoch = user.session_epoch
    idp.claims = {"raum5_rollen": ["google-konto"]}  # später mit Google verknüpft
    assert _fehler(login(client, idp)) == "google"
    with get_session() as session:
        assert session.get(User, user.id).session_epoch == epoch + 1
        entry = session.exec(select(AuditLog).where(AuditLog.action == "login_denied")).one()
        assert entry.user_id == user.id


def test_password_users_keep_access(client, idp):
    idp.claims = {"raum5_rollen": ["offline_access"], "identity_provider": None}
    response = login(client, idp)
    assert _fehler(response) is None and response.cookies.get(settings.session_cookie_name)


def test_staff_realm_is_not_affected(client, idp):
    idp.claims = {"preferred_username": "mbrucker", "sub": "staff-1", "email": "m@raum5.test",
                  "identity_provider": "google", "raum5_rollen": ["google-konto"]}
    response = login(client, idp, "staff")
    assert _fehler(response) is None and response.cookies.get(settings.session_cookie_name)


def test_blocked_providers_are_configurable(client, idp, monkeypatch):
    monkeypatch.setattr(settings, "oidc_kunden_blocked_idps", ["github"])
    monkeypatch.setattr(settings, "oidc_kunden_blocked_role", "")
    idp.claims = {"identity_provider": "google", "raum5_rollen": ["google-konto"]}
    assert _fehler(login(client, idp)) is None
    idp.claims = {"identity_provider": "GitHub", "sub": "kc-sub-9"}
    assert _fehler(login(client, idp)) == "google"
