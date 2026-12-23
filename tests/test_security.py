"""CSRF, SSRF-Schutz, Missbrauchsgrenzen und Nutzungsbedingungen."""
from __future__ import annotations

import httpx
import pytest
import respx

from backend.app import net_guard
from backend.app.config import settings
from backend.app.db import Role
from backend.app.demo.samples import SAMPLES

from .conftest import PASSWORD
from .helpers import add_member, bearer, make_user, new_tenant

CSRF = {"X-Requested-With": "inbound-lab"}


# CSRF ------------------------------------------------------------------------------------
def test_cookie_requests_need_csrf_header_and_same_origin(client, seeded):
    response = client.post("/auth/login", json={"email": "demo@inbound.local", "password": PASSWORD})
    assert response.status_code == 200
    raw = response.headers["set-cookie"]
    assert "HttpOnly" in raw and "samesite=lax" in raw.lower() and "Path=/" in raw
    # Lesen geht mit dem Cookie allein
    assert client.get("/usecases").status_code == 200
    # Schreiben nur mit eigenem Header
    blocked = client.post("/api-keys", json={"name": "Ohne Header"})
    assert blocked.status_code == 403 and blocked.json()["detail"]["code"] == "csrf"
    assert client.post("/api-keys", json={"name": "Mit Header"}, headers=CSRF).status_code == 201
    foreign = client.post("/api-keys", json={"name": "Fremd"}, headers={**CSRF, "Origin": "https://evil.example"})
    assert foreign.status_code == 403
    same = client.post("/api-keys", json={"name": "Gleich"}, headers={**CSRF, "Origin": "http://testserver"})
    assert same.status_code == 201
    assert client.request("DELETE", "/account", json={"confirm": "LÖSCHEN"}).status_code == 403


def test_api_key_ingest_needs_no_csrf_header(client, admin_headers):
    raw = client.post("/api-keys", headers=admin_headers, json={"name": "Shop"}).json()["key"]
    client.cookies.clear()
    response = client.post("/ingest", headers={"X-API-Key": raw}, json={"use_case": "kundenservice", "text": "Hallo"})
    assert response.status_code == 202


# SSRF ------------------------------------------------------------------------------------
@pytest.mark.parametrize("address", [
    "127.0.0.1", "10.1.2.3", "172.16.5.4", "192.168.0.10", "169.254.169.254", "100.64.0.1", "0.0.0.0",
    "224.0.0.1", "240.0.0.1", "255.255.255.255", "::1", "fc00::1", "fd12:3456::1", "fe80::1", "ff02::1",
    "::ffff:127.0.0.1", "::ffff:10.0.0.1", "::",
])
def test_private_addresses_are_blocked(address):
    assert net_guard.address_allowed(address) is False


@pytest.mark.parametrize("address", ["93.184.216.34", "1.1.1.1", "2606:4700:4700::1111"])
def test_public_addresses_are_allowed(address):
    assert net_guard.address_allowed(address) is True


@pytest.fixture
def strict_targets(monkeypatch):
    monkeypatch.setattr(settings, "allow_private_targets", False)
    resolved: dict[str, list[str]] = {}
    monkeypatch.setattr(net_guard, "_resolve", lambda host, port: resolved.get(host, ["93.184.216.34"]))
    return resolved


def test_connector_urls_are_checked_on_save(client, admin_headers, strict_targets):
    for url in ("http://127.0.0.1/x", "http://localhost:8000/x", "http://intern.local/x", "http://[::1]/x",
                "http://169.254.169.254/latest/meta-data", "http://user:pw@kunde.example/x"):
        response = client.post("/connectors", headers=admin_headers, json={
            "name": "x", "type": "webhook", "config": {"url": url}})
        assert response.status_code == 422, url
    oauth = client.post("/connectors", headers=admin_headers, json={
        "name": "x", "type": "rest", "config": {"url": "https://kunde.example/api",
                                                "auth": {"type": "oauth2_client_credentials",
                                                         "token_url": "http://10.0.0.5/token"}}})
    assert oauth.status_code == 422
    assert client.post("/connectors", headers=admin_headers, json={
        "name": "ok", "type": "webhook", "config": {"url": "https://kunde.example/hook"}}).status_code == 201


@respx.mock
def test_requests_go_to_the_checked_address_without_redirects(client, admin_headers, strict_targets):
    connector = client.post("/connectors", headers=admin_headers, json={
        "name": "Kunde", "type": "webhook", "config": {"url": "https://kunde.example/hook"}}).json()
    pinned = respx.post("https://93.184.216.34/hook").mock(return_value=httpx.Response(204))
    result = client.post(f"/connectors/{connector['id']}/test", headers=admin_headers, json={}).json()
    assert result["ok"], result
    request = pinned.calls.last.request
    assert request.headers["Host"] == "kunde.example"
    assert request.extensions.get("sni_hostname") == "kunde.example"

    pinned.mock(return_value=httpx.Response(302, headers={"Location": "http://127.0.0.1/admin"}))
    result = client.post(f"/connectors/{connector['id']}/test", headers=admin_headers, json={}).json()
    assert result["ok"] is False and result["status_code"] == 302
    assert pinned.call_count == 2  # der Weiterleitung wurde nicht gefolgt

    # DNS zeigt inzwischen ins interne Netz (Rebinding): blockiert, bevor eine Verbindung entsteht
    strict_targets["kunde.example"] = ["10.0.0.7"]
    result = client.post(f"/connectors/{connector['id']}/test", headers=admin_headers, json={}).json()
    assert result["ok"] is False and "nicht erlaubt" in result["error"]
    strict_targets["kunde.example"] = ["93.184.216.34", "127.0.0.1"]
    assert client.post(f"/connectors/{connector['id']}/test", headers=admin_headers, json={}).json()["ok"] is False
    assert pinned.call_count == 2


@respx.mock
def test_demo_connector_is_exempt_by_type(client, admin_headers, strict_targets):
    from .test_api import run_worker_until_idle

    respx.post("http://demo-target.test/collections/tickets/records").mock(return_value=httpx.Response(201, json={"id": 1}))
    sample = SAMPLES["kundenservice"][0]
    body = {"use_case": "kundenservice", "text": sample["text"], "sender_email": sample["sender_email"],
            "sender_name": sample["sender_name"]}  # Absender gehört zur Mail (Belegprüfung der E-Mail-Adresse)
    job_id = client.post("/ingest", headers=admin_headers, json=body).json()["job_id"]
    run_worker_until_idle()
    assert client.get(f"/jobs/{job_id}", headers=admin_headers).json()["status"] == "delivered"


def test_imap_hosts_are_checked(client, admin_headers, strict_targets, monkeypatch):
    uc = client.get("/usecases", headers=admin_headers).json()[0]
    base = {"name": "Postfach", "username": "u", "password": "p", "use_case_id": uc["id"]}
    for host in ("imaps://imap.example.org", "imap.example.org/x", "imap example.org"):
        assert client.post("/mailboxes", headers=admin_headers, json={**base, "imap_host": host}).status_code == 422
    created = client.post("/mailboxes", headers=admin_headers, json={**base, "imap_host": "imap.example.org"}).json()
    strict_targets["imap.example.org"] = ["192.168.1.5"]
    blocked = client.post(f"/mailboxes/{created['id']}/test", headers=admin_headers).json()
    # Gleiche Meldung wie bei jedem anderen Verbindungsfehler: kein Hinweis auf interne Adressen
    strict_targets["imap.example.org"] = ["93.184.216.34"]

    def refuse(address, timeout=None):
        raise ConnectionRefusedError

    monkeypatch.setattr(net_guard.socket, "create_connection", refuse)
    unreachable = client.post(f"/mailboxes/{created['id']}/test", headers=admin_headers).json()
    assert blocked == unreachable == {"ok": False, "error": "Verbindung oder Anmeldung am IMAP-Server fehlgeschlagen"}


def test_imap_connects_to_the_checked_address(strict_targets, monkeypatch):
    """Kein zweites Auflösen: DNS-Rebinding zwischen Prüfung und Verbindung greift nicht."""
    answers = iter([["93.184.216.34"], ["127.0.0.1"]])
    lookups: list[str] = []

    def resolve(host, port):
        lookups.append(host)
        return next(answers)

    connected: list[tuple] = []

    def connect(address, timeout=None):
        connected.append(address)
        raise OSError("kein Netz im Test")

    monkeypatch.setattr(net_guard, "_resolve", resolve)
    monkeypatch.setattr(net_guard.socket, "create_connection", connect)
    with pytest.raises(OSError):
        net_guard.open_imap("imap.example.org", 993, timeout=1)
    assert lookups == ["imap.example.org"] and connected == [("93.184.216.34", 993)]


# Grenzen ---------------------------------------------------------------------------------
def test_api_key_and_connector_limits(client, admin_headers, superadmin_headers, monkeypatch):
    for i in range(settings.max_api_keys):
        assert client.post("/api-keys", headers=admin_headers, json={"name": f"Key {i}"}).status_code == 201
    over = client.post("/api-keys", headers=admin_headers, json={"name": "zu viel"})
    assert over.status_code == 409 and over.json()["detail"]["limit"] == "max_api_keys"
    # Ein Superadmin kann die Grenze für einen Mandanten anheben, der Mandant selbst nicht
    client.patch("/tenant/settings", headers=admin_headers, json={"limits": {"max_api_keys": 99}})
    assert client.post("/api-keys", headers=admin_headers, json={"name": "noch"}).status_code == 409
    tenant_id = client.get("/auth/me", headers=admin_headers).json()["current_tenant"]["id"]
    client.patch(f"/tenants/{tenant_id}", headers=superadmin_headers, json={"settings": {"limits": {"max_api_keys": 6}}})
    assert client.post("/api-keys", headers=admin_headers, json={"name": "erlaubt"}).status_code == 201

    monkeypatch.setattr(settings, "max_connectors", 4)  # die Demo hat schon vier
    response = client.post("/connectors", headers=admin_headers, json={
        "name": "fünf", "type": "demo", "config": {"collection": "extra"}})
    assert response.status_code == 409
    limits = client.get("/tenant/limits", headers=admin_headers).json()
    assert limits["max_connectors"] == {"used": 4, "limit": 4}


def test_use_case_limit(client, admin_headers, monkeypatch):
    monkeypatch.setattr(settings, "max_use_cases", 4)
    config = client.get("/usecases", headers=admin_headers).json()[0]
    full = client.get(f"/usecases/{config['id']}", headers=admin_headers).json()["config"]
    assert client.post("/usecases", headers=admin_headers, json={"name": "Vier", "config": full}).status_code == 201
    response = client.post("/usecases", headers=admin_headers, json={"name": "Fünf", "config": full})
    assert response.status_code == 409 and response.json()["detail"]["code"] == "quota_exceeded"


def test_daily_job_limit(client, admin_headers, monkeypatch):
    monkeypatch.setattr(settings, "max_jobs_per_day", 2)
    body = {"use_case": "kundenservice", "text": "Wo ist mein Paket?"}
    assert client.post("/ingest", headers=admin_headers, json=body).status_code == 202
    assert client.post("/ingest", headers=admin_headers, json=body).status_code == 202
    response = client.post("/ingest", headers=admin_headers, json=body)
    assert response.status_code == 429 and response.json()["detail"]["limit"] == "max_jobs_per_day"


def test_email_and_request_size_limits(client, admin_headers):
    too_big = "ä" * (settings.max_email_bytes // 2 + 10)  # Bytes zählen, nicht Zeichen
    response = client.post("/ingest", headers=admin_headers, json={"use_case": "kundenservice", "text": too_big})
    assert response.status_code == 413
    uc = client.get("/usecases", headers=admin_headers).json()[0]
    assert client.post(f"/usecases/{uc['id']}/dry-run", headers=admin_headers, json={"text": too_big}).status_code == 413
    huge = b'{"use_case": "x", "text": "' + b"a" * (settings.max_request_bytes + 10) + b'"}'
    response = client.post("/ingest", headers={**admin_headers, "Content-Type": "application/json"}, content=huge)
    assert response.status_code == 413


def test_ingest_rate_limit(client, admin_headers, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_ingest_per_minute", 2)
    body = {"use_case": "kundenservice", "text": "Hallo"}
    assert client.post("/ingest", headers=admin_headers, json=body).status_code == 202
    assert client.post("/ingest", headers=admin_headers, json=body).status_code == 202
    assert client.post("/ingest", headers=admin_headers, json=body).status_code == 429


def test_login_rate_limit(client, seeded, monkeypatch):
    monkeypatch.setattr(settings, "rate_limit_auth_per_minute", 3)
    for _ in range(3):
        client.post("/auth/login", json={"email": "demo@inbound.local", "password": "falsch"})
    assert client.post("/auth/login", json={"email": "demo@inbound.local", "password": PASSWORD}).status_code == 429


# Nutzungsbedingungen ---------------------------------------------------------------------
def test_terms_gate_allows_only_account_endpoints(client, seeded, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "oidc")
    customer = make_user("k@example.org", issuer=settings.oidc_kunden_issuer, sub="s-1")
    from backend.app.security import create_access_token

    client.cookies.clear()
    client.cookies.set(settings.session_cookie_name, create_access_token(customer.id))
    for method, path in (("GET", "/usecases"), ("GET", "/jobs"), ("GET", "/models"),
                         ("POST", "/invites/accept"), ("GET", "/demo-target/collections?tenant=demo"),
                         ("GET", "/members")):
        response = client.request(method, path, headers=CSRF, json={"token": "x" * 30} if method == "POST" else None)
        assert response.status_code == 403, path
        assert response.json()["detail"]["code"] == "terms_required", path
    assert client.get("/auth/me").json()["terms"]["required"] is True
    assert client.get("/auth/config").status_code == 200
    assert client.get("/account").status_code == 200
    assert client.post("/auth/logout", headers=CSRF).status_code == 200
    client.cookies.set(settings.session_cookie_name, create_access_token(customer.id))
    assert client.get("/account").status_code == 401  # Abmelden beendet auch alte Cookies
    client.cookies.set(settings.session_cookie_name, create_access_token(customer.id, {"sev": 1}))
    assert client.request("DELETE", "/account", json={"confirm": "LÖSCHEN"}, headers=CSRF).status_code == 200


def test_outdated_terms_version_must_be_accepted_again(client, seeded, monkeypatch):
    monkeypatch.setattr(settings, "auth_mode", "oidc")
    customer = make_user("k2@example.org", issuer=settings.oidc_kunden_issuer, sub="s-2", terms="2020-01-01")
    tenant = new_tenant("alt")
    add_member(customer, tenant.id, Role.ADMIN)
    from backend.app.security import create_access_token

    client.cookies.clear()
    client.cookies.set(settings.session_cookie_name, create_access_token(customer.id))
    assert client.get("/usecases").status_code == 403
    me = client.post("/auth/accept-terms", json={"version": settings.terms_version}, headers=CSRF).json()
    assert me["terms"]["required"] is False
    assert client.get("/usecases").status_code == 200
    staff = make_user("team@raum5.test", issuer=settings.oidc_staff_issuer, sub="st", superadmin=True)
    monkeypatch.setattr(settings, "superadmin_staff_subjects", ["st"])
    client.cookies.set(settings.session_cookie_name, create_access_token(staff.id))
    assert client.get("/tenants").status_code == 200  # Team ist ausgenommen


def test_password_users_rejected_in_oidc_mode(client, seeded, monkeypatch):
    headers = bearer(make_user("pw@example.org"))
    monkeypatch.setattr(settings, "auth_mode", "oidc")
    assert client.get("/auth/me", headers=headers).status_code == 401


def test_empty_cookie_setting_means_automatic(monkeypatch):
    from backend.app.config import Settings

    monkeypatch.setenv("LLM_PIPELINE_COOKIE_SECURE", "")
    monkeypatch.setenv("LLM_PIPELINE_PUBLIC_BASE_URL", "https://app.example/inbound/app/")
    configured = Settings()
    assert configured.cookie_secure is None and configured.secure_cookies is True
    assert configured.cookie_path == "/inbound/app/" and configured.public_origin == "https://app.example"


def test_production_requires_oidc_secrets(monkeypatch):
    from backend.app.security import check_production_settings

    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "auth_mode", "oidc")
    monkeypatch.setattr(settings, "public_base_url", "http://insecure.example")
    monkeypatch.setattr(settings, "oidc_kunden_client_secret", None)
    monkeypatch.setattr(settings, "demo_target_token", None)
    problems = " ".join(check_production_settings())
    for name in ("PUBLIC_BASE_URL", "KUNDEN_CLIENT_SECRET", "STAFF_CLIENT_SECRET", "DEMO_TARGET_TOKEN"):
        assert name in problems


def test_production_refuses_password_login_without_override(monkeypatch):
    from backend.app.security import check_production_settings

    monkeypatch.setattr(settings, "environment", "production")
    monkeypatch.setattr(settings, "secret_key", "x" * 40)
    monkeypatch.setattr(settings, "encryption_key", "k")
    monkeypatch.setattr(settings, "auth_mode", "password")
    monkeypatch.setattr(settings, "allow_password_auth_in_production", False)
    assert any("Passwort-Anmeldung" in p for p in check_production_settings())
    monkeypatch.setattr(settings, "allow_password_auth_in_production", True)
    assert check_production_settings() == []
    monkeypatch.setattr(settings, "environment", "test")
    monkeypatch.setattr(settings, "allow_password_auth_in_production", False)
    assert check_production_settings() == []
