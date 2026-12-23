from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_TMP = Path(tempfile.mkdtemp(prefix="ilab-tests-"))
os.environ.update(
    {
        "LLM_PIPELINE_ENVIRONMENT": "test",
        # TEST_DATABASE_URL=postgresql+psycopg://... lässt dieselben Tests gegen Postgres laufen (CI)
        "LLM_PIPELINE_DATABASE_URL": os.environ.get("TEST_DATABASE_URL", f"sqlite:///{_TMP / 'test.db'}"),
        "LLM_PIPELINE_AUTO_CREATE_SCHEMA": "false",
        "LLM_PIPELINE_LLM_MODEL_IDS": '["mock"]',
        "LLM_PIPELINE_LLM_DEFAULT_MODEL": "mock",
        "LLM_PIPELINE_SECRET_KEY": "test-secret-key-for-jwt-signing-32b",
        "LLM_PIPELINE_DEMO_TARGET_BASE_URL": "http://demo-target.test",
        "LLM_PIPELINE_RETRY_BASE_SECONDS": "0",
        "LLM_PIPELINE_SMTP_HOST": "",
        "LLM_PIPELINE_AUTH_MODE": "password",
        "LLM_PIPELINE_PUBLIC_BASE_URL": "http://testserver",
        "LLM_PIPELINE_ALLOW_PRIVATE_TARGETS": "true",
        "LLM_PIPELINE_MONITORING_EVENTS_DIR": "",
        # Standard ist nur lesen; die Tests decken alle Modi ab (Sperre: tests/test_mailboxes_api.py)
        "LLM_PIPELINE_MAIL_ACCESS_MODES": '["read_only", "drafts", "send_with_approval"]',
        # Alle Mandanten dürfen Postfächer nutzen; die Sperre prüft tests/test_mail_gate.py
        "LLM_PIPELINE_MAIL_TENANT_IDS": '["*"]',
        # Keine echten DNS-Abfragen in Tests; Prüfungen mit festen Antworten über set_resolver()
        "LLM_PIPELINE_DNS_ENABLED": "false",
        "LLM_PIPELINE_SPAM_FEEDS_DIR": str(_TMP / "feeds"),
        "LLM_PIPELINE_PSEUDONYMIZE_MODELS": "external",
    }
)

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import SQLModel  # noqa: E402

from backend.app.db import get_session  # noqa: E402
from backend.app.db import session as db_session
from backend.app.demo.seed import seed_demo  # noqa: E402
from backend.app.llm.setup import initialize_models  # noqa: E402

PASSWORD = "demo-password-123"


@pytest.fixture(autouse=True)
def fresh_db():
    from backend.app import ratelimit

    ratelimit.reset()
    db_session.engine.dispose()
    SQLModel.metadata.drop_all(db_session.engine)
    SQLModel.metadata.create_all(db_session.engine)
    db_session.engine.dispose()
    initialize_models()
    yield


@pytest.fixture
def seeded():
    with get_session() as session:
        return seed_demo(session, superadmin_password=PASSWORD, admin_password=PASSWORD, model_id="mock")


@pytest.fixture
def client():
    from backend.app.main import app

    with TestClient(app) as test_client:
        yield test_client


def login(client: TestClient, email: str, password: str = PASSWORD) -> dict[str, str]:
    response = client.post("/auth/login", json={"email": email, "password": password})
    assert response.status_code == 200, response.text
    return {"Authorization": f"Bearer {response.json()['access_token']}"}


@pytest.fixture
def admin_headers(client, seeded):
    return login(client, "demo@inbound.local")


@pytest.fixture
def superadmin_headers(client, seeded):
    return {**login(client, "admin@inbound.local"), "X-Tenant": "demo"}


@pytest.fixture
def idp(monkeypatch):
    """Nachgebauter Keycloak (tests/oidc_helpers.py) für Anmeldungen über OIDC."""
    import respx

    from .oidc_helpers import FakeIdP, configure

    configure(monkeypatch)
    fake = FakeIdP()
    with respx.mock(assert_all_called=False) as router:
        fake.install(router)
        yield fake

