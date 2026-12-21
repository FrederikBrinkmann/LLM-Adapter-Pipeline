"""Nachgebautes Keycloak für Tests: eigener RSA-Schlüssel, Discovery, JWKS und Token-Endpunkt."""
from __future__ import annotations

import base64
import hashlib
import json
import time
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import jwt
import respx
from cryptography.hazmat.primitives.asymmetric import rsa

from backend.app import oidc
from backend.app.config import settings

KUNDEN = "https://idp.test/auth/realms/kunden"
STAFF = "https://idp.test/auth/realms/raum5"
PUBLIC = "https://app.test/inbound/app"


def _key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


@dataclass
class FakeIdP:
    key: Any = field(default_factory=_key)
    kid: str = "test-key-1"
    claims: dict[str, Any] = field(default_factory=dict)  # Überschreibungen für das nächste ID-Token
    token_override: str | None = None
    token_requests: list[dict[str, list[str]]] = field(default_factory=list)
    last_nonce: str | None = None

    def jwk(self) -> dict[str, Any]:
        data = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
        return {**data, "kid": self.kid, "use": "sig", "alg": "RS256"}

    def discovery(self, issuer: str) -> dict[str, Any]:
        return {
            "issuer": issuer,
            "authorization_endpoint": issuer + "/protocol/openid-connect/auth",
            "token_endpoint": issuer + "/protocol/openid-connect/token",
            "jwks_uri": issuer + "/protocol/openid-connect/certs",
            "end_session_endpoint": issuer + "/protocol/openid-connect/logout",
        }

    def id_token(self, issuer: str, client_id: str, nonce: str) -> str:
        now = int(time.time())
        claims = {
            "iss": issuer, "aud": client_id, "azp": client_id, "sub": "kc-sub-1", "nonce": nonce,
            "iat": now, "exp": now + 300, "email": "kunde@example.org", "email_verified": False,
            "name": "Kim Kunde", "preferred_username": "kunde@example.org",
        }
        claims.update(self.claims)
        claims = {k: v for k, v in claims.items() if v is not None}
        return jwt.encode(claims, self.key, algorithm="RS256", headers={"kid": self.kid})

    def install(self, router: respx.MockRouter) -> None:
        for issuer, client_id in ((KUNDEN, "inbound"), (STAFF, "inbound-staff")):
            doc = self.discovery(issuer)
            router.get(issuer + "/.well-known/openid-configuration").mock(return_value=httpx.Response(200, json=doc))
            router.get(doc["jwks_uri"]).mock(side_effect=lambda request: httpx.Response(200, json={"keys": [self.jwk()]}))

            def token(request: httpx.Request, issuer=issuer, client_id=client_id) -> httpx.Response:
                form = parse_qs(request.content.decode())
                self.token_requests.append(form)
                if form.get("code") != ["good-code"]:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                token = self.token_override or self.id_token(issuer, client_id, self.last_nonce or "")
                return httpx.Response(200, json={"id_token": token, "access_token": "at", "token_type": "Bearer"})

            router.post(doc["token_endpoint"]).mock(side_effect=token)


def configure(monkeypatch, staff_usernames=("mbrucker",)) -> None:
    monkeypatch.setattr(settings, "auth_mode", "oidc")
    monkeypatch.setattr(settings, "public_base_url", PUBLIC)
    monkeypatch.setattr(settings, "cookie_secure", False)  # TestClient spricht http
    monkeypatch.setattr(settings, "oidc_kunden_issuer", KUNDEN)
    monkeypatch.setattr(settings, "oidc_staff_issuer", STAFF)
    monkeypatch.setattr(settings, "oidc_kunden_client_secret", "kunden-secret")
    monkeypatch.setattr(settings, "oidc_staff_client_secret", "staff-secret")
    monkeypatch.setattr(settings, "superadmin_staff_usernames", list(staff_usernames))
    oidc.clear_caches()


def start(client, provider: str = "kunden", **params):
    response = client.get(f"/auth/oidc/{provider}/start", params=params, follow_redirects=False)
    assert response.status_code == 303, response.text
    query = parse_qs(urlsplit(response.headers["location"]).query)
    state_cookie = response.cookies.get(settings.state_cookie_name)
    return response, query, state_cookie


def login(client, idp: FakeIdP, provider: str = "kunden", *, next_path: str = "/", code: str = "good-code",
          state: str | None = None, with_cookie: bool = True, **callback_params):
    """Startet die Anmeldung und ruft den Callback auf. Liefert die Antwort des Callbacks."""
    _, query, state_cookie = start(client, provider, next=next_path)
    idp.last_nonce = query["nonce"][0]
    client.cookies.clear()
    if with_cookie:
        client.cookies.set(settings.state_cookie_name, state_cookie)
    params = {"code": code, "state": state or query["state"][0], **callback_params}
    response = client.get(f"/auth/oidc/{provider}/callback", params=params, follow_redirects=False)
    session_cookie = response.cookies.get(settings.session_cookie_name)
    # Der TestClient spricht die Pfade ohne /inbound/app/api an: Cookie pfadlos übernehmen
    client.cookies.clear()
    if session_cookie:
        client.cookies.set(settings.session_cookie_name, session_cookie)
    return response


def pkce_ok(verifier: str, challenge: str) -> bool:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).rstrip(b"=").decode() == challenge


CSRF = {"X-Requested-With": "inbound-lab"}
