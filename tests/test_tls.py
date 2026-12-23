"""TLS eigener Verbindungen: gehärteter Kontext, Option "nur TLS 1.3", Anzeige der Aushandlung.

Gegen einen echten lokalen TLS-Server (tests/fake_imap_server.py) mit einer Test-CA, die erst im
Test entsteht.
"""
from __future__ import annotations

import socket
import ssl

import pytest
from sqlmodel import select

from backend.app.channels import ChannelError, ImapSource, ServerConfig, connect
from backend.app.channels.base import FetchLimits
from backend.app.db import Job, Mailbox, get_session
from backend.app.services.mail import poll_mailbox

from . import fake_imap_server
from .fake_mail import mail


def test_context_is_hardened():
    context = connect.tls_context()
    assert context.minimum_version == ssl.TLSVersion.TLSv1_2
    assert context.verify_mode == ssl.CERT_REQUIRED and context.check_hostname
    assert context.options & ssl.OP_NO_COMPRESSION
    tls12 = [c for c in context.get_ciphers() if c["protocol"] == "TLSv1.2"]
    assert tls12 and all(c["kea"] == "kx-ecdhe" and c["aead"] for c in tls12)
    assert connect.tls_context(tls13_only=True).minimum_version == ssl.TLSVersion.TLSv1_3


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


@pytest.fixture
def tls_server(tmp_path, monkeypatch, request):
    max_tls = getattr(request, "param", None)
    mails = tmp_path / "mails"
    mails.mkdir()
    (mails / "001.eml").write_bytes(mail(1, sender="kundin@example.org"))
    port = _free_port()
    server, versions = fake_imap_server.serve(port, mails, tmp_path / "cert", max_tls=max_tls)
    original = connect.tls_context

    def trusting_test_ca(tls13_only: bool = False) -> ssl.SSLContext:
        context = original(tls13_only)
        context.load_verify_locations(cafile=str(tmp_path / "cert" / "ca.pem"))
        return context

    monkeypatch.setattr(connect, "tls_context", trusting_test_ca)
    yield port, versions, mails
    server.shutdown()
    server.server_close()


def config(port: int, *, tls13_only: bool = False) -> ServerConfig:
    return ServerConfig("localhost", port, "ssl", fake_imap_server.USER, fake_imap_server.PASSWORD, timeout=5,
                        tls13_only=tls13_only)


def test_check_reports_negotiated_tls13(tls_server):
    port, _, _ = tls_server
    result = ImapSource(config(port)).check()
    assert result["ok"] and result["messages"] == 1
    assert result["tls"]["version"] == "TLSv1.3" and result["tls"]["cipher"].startswith("TLS_")


@pytest.mark.parametrize("tls_server", [ssl.TLSVersion.TLSv1_2], indirect=True)
def test_tls12_server_works_with_ecdhe_aead(tls_server):
    port, _, _ = tls_server
    result = ImapSource(config(port)).check()
    assert result["tls"]["version"] == "TLSv1.2"
    assert "ECDHE" in result["tls"]["cipher"] and ("GCM" in result["tls"]["cipher"]
                                                   or "CHACHA20" in result["tls"]["cipher"])


@pytest.mark.parametrize("tls_server", [ssl.TLSVersion.TLSv1_2], indirect=True)
def test_tls13_only_refuses_tls12_server(tls_server):
    port, _, _ = tls_server
    with pytest.raises(ChannelError):
        ImapSource(config(port, tls13_only=True)).check()


def test_unknown_ca_is_refused(tls_server, monkeypatch):
    port, _, _ = tls_server
    monkeypatch.setattr(connect, "tls_context", lambda tls13_only=False: ssl.create_default_context())
    with pytest.raises(ChannelError):
        ImapSource(config(port)).check()


def test_fetch_reads_messages_without_changes(tls_server):
    port, _, _ = tls_server
    source = ImapSource(config(port))
    items = [i for i in source.fetch(None, FetchLimits()) if i.raw]
    assert len(items) == 1 and b"kundin@example.org" in items[0].raw
    assert source.last_tls["version"] == "TLSv1.3"


def test_poll_and_connection_test_store_tls_on_mailbox(tls_server, client, admin_headers):
    port, _, _ = tls_server
    use_case = client.get("/usecases", headers=admin_headers).json()[0]["id"]
    created = client.post("/mailboxes", headers=admin_headers, json={
        "name": "Lokal", "host": "localhost", "port": port, "username": fake_imap_server.USER,
        "password": fake_imap_server.PASSWORD, "use_case_id": use_case}).json()
    assert created["tls_min_version"] == "1.2" and created["tls_info"] == {}
    tested = client.post(f"/mailboxes/{created['id']}/test", headers=admin_headers).json()
    assert tested["ok"] and tested["tls"]["version"] == "TLSv1.3"
    with get_session() as session:
        assert poll_mailbox(session, session.get(Mailbox, created["id"])) == 1
        assert session.exec(select(Job).where(Job.mailbox_id == created["id"])).one()
    stored = client.get(f"/mailboxes/{created['id']}", headers=admin_headers).json()
    assert stored["tls_info"]["inbound"]["version"] == "TLSv1.3"
    updated = client.patch(f"/mailboxes/{created['id']}", headers=admin_headers, json={"tls_min_version": "1.3"})
    assert updated.json()["tls_min_version"] == "1.3"
    assert client.patch(f"/mailboxes/{created['id']}", headers=admin_headers,
                        json={"tls_min_version": "1.1"}).status_code == 422
