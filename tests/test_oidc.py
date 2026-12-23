"""Anmeldung über Keycloak (OIDC) mit nachgebautem Identity Provider."""
from __future__ import annotations

import time
from urllib.parse import parse_qs, urlsplit

import jwt
import pytest
from sqlmodel import select

from backend.app.config import settings
from backend.app.db import Membership, Tenant, UseCase, User, get_session

from .oidc_helpers import (
    CSRF,
    KUNDEN,
    PUBLIC,
    FakeIdP,
    login,
    pkce_ok,
    start,
)



def _fehler(response) -> str | None:
    assert response.status_code == 303, response.text
    location = response.headers["location"]
    assert location.startswith(PUBLIC + "/")
    return parse_qs(urlsplit(location).query).get("fehler", [None])[0]


# Start ---------------------------------------------------------------------------------
def test_start_builds_pkce_request_and_state_cookie(client, idp):
    response, query, state_cookie = start(client, "kunden", next="/usecases")
    location = response.headers["location"]
    assert location.startswith(KUNDEN + "/protocol/openid-connect/auth?")
    assert query["client_id"] == ["inbound"]
    assert query["redirect_uri"] == [PUBLIC + "/api/auth/oidc/kunden/callback"]
    assert query["code_challenge_method"] == ["S256"]
    assert query["scope"] == ["openid email profile"]
    assert "kc_idp_hint" not in query
    raw = response.headers["set-cookie"]
    assert "HttpOnly" in raw and "samesite=lax" in raw.lower() and "Path=/inbound/app/api/auth/oidc/" in raw
    stored = jwt.decode(state_cookie, settings.secret_key, algorithms=["HS256"])
    assert stored["next"] == "/usecases" and stored["state"] == query["state"][0]
    assert pkce_ok(stored["verifier"], query["code_challenge"][0])


def test_google_hint_only_for_customers(client, idp, monkeypatch):
    _, query, _ = start(client, "kunden", idp="google")
    assert "kc_idp_hint" not in query  # Standard: Google im Kunden-Realm gesperrt
    assert client.get("/auth/config").json()["google"] is False
    monkeypatch.setattr(settings, "oidc_kunden_blocked_idps", [])
    assert client.get("/auth/config").json()["google"] is True
    _, query, _ = start(client, "kunden", idp="google")
    assert query["kc_idp_hint"] == ["google"]
    _, query, _ = start(client, "staff", idp="google")
    assert "kc_idp_hint" not in query
    assert client.get("/auth/oidc/unbekannt/start", follow_redirects=False).headers["location"].endswith(
        "fehler=anmeldung")


def test_unsafe_next_falls_back_to_root(client, idp):
    for bad in ("//evil.example/x", "https://evil.example", "/\\evil", "/a/../../b"):
        response = login(client, idp, next_path=bad)
        assert response.headers["location"] == PUBLIC + "/", bad


@pytest.mark.parametrize("bad", [
    "/..%2f..%2frechnungen/", "/..%2F..%2Frechnungen/", "/%2e%2e/%2e%2e/rechnungen/", "/a/%2E%2E/b",
    "/%252e%252e/x", "/%2f%2fevil.example/x", "/%5cevil", "/x%0d%0aSet-Cookie:a=b", "/.", "/a/./b",
    "/%25252e%25252e/x",
])
def test_next_is_checked_after_decoding(bad):
    from backend.app.oidc import safe_next

    assert safe_next(bad) == "/"


@pytest.mark.parametrize("good", ["/", "/usecases", "/inbox?view=all", "/inbox?q=M%C3%BCller", "/einladung"])
def test_harmless_next_is_kept(good):
    from backend.app.oidc import safe_next

    assert safe_next(good) == good


def test_password_endpoints_disabled_in_oidc_mode(client, idp):
    assert client.post("/auth/login", json={"email": "a@b.c", "password": "x" * 12}).status_code == 404
    assert client.post("/auth/password", json={"current_password": "x", "new_password": "y" * 12}).status_code == 404
    config = client.get("/auth/config").json()
    assert config["mode"] == "oidc" and config["account_url"] == KUNDEN + "/account"


# Callback ------------------------------------------------------------------------------
def test_customer_signup_terms_then_sandbox(client, idp):
    response = login(client, idp, next_path="/usecases")
    assert response.headers["location"] == PUBLIC + "/usecases"
    raw = response.headers["set-cookie"]
    assert settings.session_cookie_name in raw and "HttpOnly" in raw and "Path=/inbound/app/" in raw
    sent = idp.token_requests[-1]
    assert sent["grant_type"] == ["authorization_code"] and sent["client_secret"] == ["kunden-secret"]
    assert sent["redirect_uri"] == [PUBLIC + "/api/auth/oidc/kunden/callback"]

    with get_session() as session:
        user = session.exec(select(User).where(User.subject == "kc-sub-1")).one()
        assert user.issuer == KUNDEN and user.password_hash is None and not user.is_superadmin
        assert session.exec(select(Tenant).where(Tenant.owner_user_id == user.id)).first() is None

    me = client.get("/auth/me").json()
    assert me["terms"]["required"] is True and me["tenants"] == []
    blocked = client.get("/usecases")
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "terms_required"
    # Zustimmen ohne CSRF-Header geht nicht
    assert client.post("/auth/accept-terms", json={"version": settings.terms_version}).status_code == 403
    assert client.post("/auth/accept-terms", json={"version": "1999-01-01"}, headers=CSRF).status_code == 409
    accepted = client.post("/auth/accept-terms", json={"version": settings.terms_version}, headers=CSRF)
    assert accepted.status_code == 200, accepted.text
    me = accepted.json()
    assert me["terms"]["required"] is False
    assert me["current_tenant"]["is_sandbox"] is True and me["current_role"] == "admin"
    use_cases = client.get("/usecases").json()
    assert len(use_cases) == 3
    with get_session() as session:
        user = session.exec(select(User).where(User.subject == "kc-sub-1")).one()
        assert user.terms_version == settings.terms_version and user.terms_accepted_at is not None
        sandbox = session.exec(select(Tenant).where(Tenant.owner_user_id == user.id)).one()
        uc = session.exec(select(UseCase).where(UseCase.tenant_id == sandbox.id)).first()
        from backend.app.services.usecases import load_config

        assert load_config(session, uc.id, uc.current_version).default_model == "mock"
    # Zweite Zustimmung oder Anmeldung legt keine zweite Sandbox an
    client.post("/auth/accept-terms", json={"version": settings.terms_version}, headers=CSRF)
    login(client, idp)
    with get_session() as session:
        assert len(session.exec(select(Tenant).where(Tenant.is_sandbox == True)).all()) == 1  # noqa: E712


def test_email_is_informational_and_updates(client, idp):
    login(client, idp)
    idp.claims = {"email": "neu@example.org", "name": "Kim Neu"}
    login(client, idp)
    with get_session() as session:
        users = session.exec(select(User)).all()
        assert len(users) == 1 and users[0].email == "neu@example.org" and users[0].name == "Kim Neu"
    # Andere sub mit derselben E-Mail ist ein anderer Benutzer
    idp.claims = {"sub": "kc-sub-2", "email": "neu@example.org"}
    login(client, idp)
    with get_session() as session:
        assert len(session.exec(select(User)).all()) == 2


def test_terms_declined_shows_friendly_message(client, idp):
    response = client.get("/auth/oidc/kunden/callback", follow_redirects=False,
                          params={"error": "access_denied", "error_description": "termsAndConditionsDeclined"})
    assert _fehler(response) == "agb"
    other = client.get("/auth/oidc/kunden/callback", follow_redirects=False,
                       params={"error": "access_denied", "error_description": "<script>alert(1)</script>"})
    assert _fehler(other) == "anmeldung"
    assert "script" not in other.headers["location"]


@pytest.mark.parametrize(
    "claims",
    [
        {"aud": "anderer-client", "azp": "anderer-client"},
        {"iss": "https://idp.test/auth/realms/fremd"},
        {"exp": int(time.time()) - 3600, "iat": int(time.time()) - 7200},
        {"iat": int(time.time()) + 3600, "exp": int(time.time()) + 7200},
        {"azp": "anderer-client"},
        {"nonce": "falsch"},
        {"sub": None},
    ],
    ids=["aud", "iss", "expired", "iat-future", "azp", "nonce", "sub-missing"],
)
def test_invalid_id_token_is_rejected(client, idp, claims):
    idp.claims = claims
    response = login(client, idp)
    assert _fehler(response) == "anmeldung"
    assert settings.session_cookie_name not in response.headers.get("set-cookie", "") or \
        f"{settings.session_cookie_name}=\"\"" in response.headers.get("set-cookie", "")
    with get_session() as session:
        assert session.exec(select(User)).first() is None


def test_wrong_algorithm_and_unknown_key_are_rejected(client, idp):
    now = int(time.time())
    base = {"iss": KUNDEN, "aud": "inbound", "sub": "x", "iat": now, "exp": now + 300}
    idp.token_override = jwt.encode({**base, "nonce": "n"}, "geheim" * 8, algorithm="HS256")
    assert _fehler(login(client, idp)) == "anmeldung"
    other_key = FakeIdP()
    idp.token_override = jwt.encode({**base, "nonce": "n"}, other_key.key, algorithm="RS256",
                                    headers={"kid": "unbekannt"})
    assert _fehler(login(client, idp)) == "anmeldung"
    with get_session() as session:
        assert session.exec(select(User)).first() is None


def test_state_checks(client, idp):
    assert _fehler(login(client, idp, state="manipuliert")) == "abgelaufen"
    assert _fehler(login(client, idp, with_cookie=False)) == "abgelaufen"
    # state-Cookie eines anderen Anbieters gilt nicht
    _, query, cookie = start(client, "staff")
    client.cookies.set(settings.state_cookie_name, cookie)
    response = client.get("/auth/oidc/kunden/callback", params={"code": "good-code", "state": query["state"][0]},
                          follow_redirects=False)
    assert _fehler(response) == "abgelaufen"
    # Ein Sitzungs-Token ist kein state-Cookie
    from backend.app.security import create_access_token

    client.cookies.set(settings.state_cookie_name, create_access_token(1))
    response = client.get("/auth/oidc/kunden/callback", params={"code": "good-code", "state": "x"},
                          follow_redirects=False)
    assert _fehler(response) == "abgelaufen"
    client.cookies.clear()
    assert _fehler(login(client, idp, code="falscher-code")) == "anmeldung"


# Mitarbeiter-Realm -----------------------------------------------------------------------
def test_staff_allowlist(client, idp):
    idp.claims = {"preferred_username": "fremd", "sub": "staff-1"}
    assert _fehler(login(client, idp, "staff")) == "kein-zugang"
    with get_session() as session:
        assert session.exec(select(User)).first() is None

    idp.claims = {"preferred_username": "MBrucker", "sub": "staff-2", "email": "m@raum5.test"}
    response = login(client, idp, "staff")
    assert response.headers["location"] == PUBLIC + "/"
    me = client.get("/auth/me").json()
    assert me["user"]["is_superadmin"] is True and me["terms"]["required"] is False
    assert client.get("/tenants").status_code == 200
    with get_session() as session:
        assert session.exec(select(Membership)).first() is None  # keine Sandbox für das Team
        assert session.exec(select(Tenant)).first() is None


def test_customer_realm_never_grants_superadmin(client, idp):
    idp.claims = {"preferred_username": "mbrucker"}
    login(client, idp, "kunden")
    assert client.get("/auth/me").json()["user"]["is_superadmin"] is False
    client.post("/auth/accept-terms", json={"version": settings.terms_version}, headers=CSRF)
    assert client.get("/tenants").status_code == 403


def test_removed_from_allowlist_loses_access(client, idp, monkeypatch):
    idp.claims = {"preferred_username": "mbrucker", "sub": "staff-3"}
    login(client, idp, "staff")
    assert client.get("/tenants").status_code == 200
    monkeypatch.setattr(settings, "superadmin_staff_usernames", [])
    assert _fehler(login(client, idp, "staff")) == "kein-zugang"
    # Die alte Sitzung gilt nicht mehr: der Benutzer ist kein Superadmin mehr
    with get_session() as session:
        user = session.exec(select(User).where(User.subject == "staff-3")).one()
    from backend.app.security import create_access_token

    client.cookies.set(settings.session_cookie_name, create_access_token(user.id))
    assert client.get("/tenants").status_code == 401


# Abmelden ------------------------------------------------------------------------------
def test_logout_redirects_to_keycloak_and_clears_cookie(client, idp):
    login(client, idp)
    assert client.post("/auth/logout").status_code == 403  # CSRF-Header fehlt
    response = client.post("/auth/logout", headers=CSRF)
    assert response.status_code == 200
    target = urlsplit(response.json()["redirect"])
    assert f"{target.scheme}://{target.netloc}{target.path}" == KUNDEN + "/protocol/openid-connect/logout"
    query = parse_qs(target.query)
    assert query["client_id"] == ["inbound"] and query["post_logout_redirect_uri"] == [PUBLIC + "/"]
    assert "id_token_hint" in query
    assert 'ilab_session=""' in response.headers["set-cookie"] or "Max-Age=0" in response.headers["set-cookie"]
    client.cookies.clear()
    assert client.get("/auth/me").status_code == 401


def test_bearer_tokens_are_ignored_in_oidc_mode(client, idp):
    login(client, idp)
    token = client.cookies.get(settings.session_cookie_name)
    client.cookies.clear()
    assert client.get("/auth/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401
