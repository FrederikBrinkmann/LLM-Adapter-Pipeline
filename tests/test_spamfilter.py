"""Spamfilter: Sperrlisten (mit kleinen Test-Listen), DNS-Sperrlisten, Inhalt, Freigabe "Kein Spam"."""
from __future__ import annotations

import io
import json
import tarfile
from email.message import EmailMessage
from pathlib import Path

import pytest
from sqlmodel import select

from backend.app.config import settings
from backend.app.db import AuditLog, Job, JobStatus, get_session
from backend.app.security import dnsbl, feeds, spamfilter, urls
from backend.app.security.dns import StaticResolver, set_resolver
from backend.app.security.feeds.sources import Feed

from .test_api import run_worker_until_idle

FIXTURES = Path(__file__).parent / "fixtures" / "feeds"


def fixture_feeds() -> tuple[list[Feed], dict[str, bytes]]:
    archive = io.BytesIO()
    with tarfile.open(fileobj=archive, mode="w:gz") as tar:
        data = b"malware-download.example\ntrojaner.test\ndropper.example\nbad-macro.test\nloader.example\n"
        info = tarfile.TarInfo("malware/domains")
        info.size = len(data)
        tar.addfile(info, io.BytesIO(data))
    payloads = {
        "phish": (FIXTURES / "phishing.txt").read_bytes(),
        "adult": (FIXTURES / "adult.hosts").read_bytes(),
        "malware": archive.getvalue(),
        "wegwerf": (FIXTURES / "disposable.txt").read_bytes(),
    }
    test_feeds = [
        Feed("phish", "phishing", "https://feeds.test/phish.txt", "domains", "Test", "Test", True),
        Feed("adult", "adult", "https://feeds.test/adult.hosts", "hosts", "Test", "Test", True),
        Feed("malware", "malware", "https://feeds.test/malware.tar.gz", "tar:malware/domains", "Test", "Test", True),
        Feed("wegwerf", "disposable", "https://feeds.test/wegwerf.txt", "domains", "Test", "Test", True),
    ]
    return test_feeds, payloads


@pytest.fixture
def store(tmp_path, monkeypatch):
    test_feeds, payloads = fixture_feeds()
    events = []
    monkeypatch.setattr("backend.app.monitoring.emit", lambda *a, **k: events.append((a, k)))
    manifest = feeds.update(tmp_path, test_feeds, fetch=lambda feed: payloads[feed.name])
    assert manifest["kinds"]["phishing"]["entries"] == 5
    assert {k["feed"] for _, k in events} == {"phishing", "adult", "malware", "disposable"}
    monkeypatch.setattr(settings, "spam_feeds_dir", str(tmp_path))
    loaded = feeds.reload_store(tmp_path)
    yield loaded
    feeds.reload_store(Path(settings.spam_feeds_dir or tmp_path / "leer"))


def test_feed_parsing_normalizes_and_deduplicates(store):
    assert store.lookup("camgirls-live.example")[0].kind == "adult"  # www. entfernt
    assert store.lookup("mail.login-sparkasse-sicherheit.example")[0].domain == "login-sparkasse-sicherheit.example"
    assert store.lookup("trojaner.test")[0].kind == "malware"
    assert store.lookup("ignoriert.example") == []  # ::1 ist kein gültiger hosts-Eintrag für Sperren
    assert store.lookup("example") == []  # nie die Endung allein
    status = feeds.status(store.directory)
    assert status["phishing"]["entries"] == 5 and status["phishing"]["age_hours"] == 0


def test_failed_update_keeps_last_good_list(store, tmp_path):
    test_feeds, payloads = fixture_feeds()

    def broken(feed: Feed) -> bytes:
        if feed.kind == "phishing":
            raise OSError("Netz weg")
        return payloads[feed.name]

    feeds.update(tmp_path, test_feeds, fetch=broken)
    again = feeds.FeedStore(tmp_path)
    assert again.lookup("bank-verify.test")  # alter Stand bleibt
    manifest = json.loads((tmp_path / "manifest.json").read_text())
    assert "last_error_at" in manifest["feeds"]["phish"]


def test_tiny_or_malformed_feed_is_rejected(tmp_path):
    feed = Feed("x", "phishing", "https://feeds.test/x", "domains", "Test", "Test", True)
    feeds.update(tmp_path, [feed], fetch=lambda _: b"<html>Fehlerseite</html>\n")
    assert not (tmp_path / "phishing.txt").exists()


def test_download_requires_https():
    with pytest.raises(ValueError):
        feeds._download(Feed("x", "phishing", "http://feeds.test/x", "domains", "T", "T", True))


@pytest.mark.parametrize("text,expected", [
    ("Klicken Sie hier: https://bank-verify.test/login", "bank-verify.test"),
    ("hxxps://secure-login[.]test/konto", "secure-login.test"),
    ("Besuch www.konto-update(dot)example jetzt", "konto-update.example"),
    ("Link: https://xn--mnchen-3ya.example/pfad", "xn--mnchen-3ya.example"),
    ("Link: https://münchen.example/pfad", "xn--mnchen-3ya.example"),
])
def test_url_extraction_handles_obfuscation_and_punycode(text, expected):
    found = urls.url_domains(urls.extract_urls(text)) + urls.text_domains(text)
    assert expected in found


def test_html_link_targets_count(store):
    report = spamfilter.assess(text="Bitte bestätigen", links=["https://paypal-konto-check.example/x"], store=store)
    assert "link_blocklisted" in {s.code for s in report.signals}


# DNS-Sperrlisten ----------------------------------------------------------------------
@pytest.fixture
def dnsbl_on(monkeypatch):
    monkeypatch.setattr(settings, "dnsbl_enabled", True)
    monkeypatch.setattr(settings, "dnsbl_ip_zones", ["zen.spamhaus.org"])
    monkeypatch.setattr(settings, "dnsbl_domain_zones", ["dbl.spamhaus.org"])
    yield
    set_resolver(None)


@pytest.mark.parametrize("answer,expected", [
    (["127.0.0.2"], "listed"), ([], "none"), (["127.255.255.254"], "blocked"), (None, "failed"),
])
def test_dnsbl_response_codes(dnsbl_on, answer, expected):
    name = "5.113.0.203.zen.spamhaus.org"
    resolver = StaticResolver({(name, "A"): answer or []}, failing={name} if answer is None else set())
    hits, failed = dnsbl.check_ip("203.0.113.5", resolver)
    if expected == "listed":
        assert hits and hits[0].code == "127.0.0.2" and not failed
    elif expected == "none":
        assert hits == [] and not failed
    else:  # gesperrter Resolver oder Zeitlimit: nie als Treffer werten
        assert hits == [] and failed


def test_dnsbl_off_by_default_does_not_query():
    resolver = StaticResolver()
    assert dnsbl.check_ip("203.0.113.5", resolver) == ([], False)
    assert resolver.queries == []


def test_dqs_key_is_used_but_never_logged(dnsbl_on, tmp_path, monkeypatch, caplog):
    key_file = tmp_path / "dqs.key"
    key_file.write_text("abcdef0123456789abcdef\n")
    monkeypatch.setattr(settings, "dnsbl_dqs_key_file", str(key_file))
    dnsbl._dqs_key.cache_clear()
    resolver = StaticResolver(failing={"5.113.0.203.abcdef0123456789abcdef.zen.dq.spamhaus.net"})
    try:
        dnsbl.check_ip("203.0.113.5", resolver)
    finally:
        dnsbl._dqs_key.cache_clear()
    assert resolver.queries[0][0].startswith("5.113.0.203.abcdef0123456789abcdef.zen.dq.spamhaus.net")
    assert "abcdef0123456789abcdef" not in caplog.text


def test_dnsbl_hit_raises_spam_score(dnsbl_on, store):
    set_resolver(StaticResolver({("5.113.0.203.zen.spamhaus.org", "A"): ["127.0.0.4"]}))
    report = spamfilter.assess(text="Hallo", connecting_ip="203.0.113.5", store=store)
    assert "dnsbl_ip" in {s.code for s in report.signals}


# Inhalt -------------------------------------------------------------------------------
SPAM = [
    ("YOU HAVE WON A PRIZE!!!", "Sie haben gewonnen! Jetzt hier klicken: http://bit.ly/abc Hot singles warten, "
                                "xxx camgirls und porn videos gratis."),
    ("Potenzmittel", "Viagra und Cialis ohne Rezept, Online-Casino mit Freispiele und Jackpot."),
    ("Investment", "Guaranteed returns! Double your bitcoin in 24 hours. Act now, limited time offer, "
                   "100% free. Dear friend, unclaimed funds await."),
]
HAM = [
    ("Erwachsenenbildung", "Anmeldung zum Kurs der Volkshochschule (Erwachsenenbildung) am Montag."),
    ("Schadenmeldung", "Angaben zur Person: Geschlecht/Sex: weiblich. Sexualmedizinische Beratung nach dem Unfall, "
                       "Arztbericht folgt."),
    ("Leistungsantrag", "Diagnose: sexuell übertragbare Infektion, Behandlung beim Hausarzt, Rechnung anbei."),
    ("Kündigung", "Hiermit kündige ich meinen Vertrag zum 31.12. Bitte bestätigen Sie den Eingang."),
    ("Rückruf", "Ich bin unter 0711 1234567 erreichbar. Mehr unter https://www.example.org/kontakt"),
]


@pytest.mark.parametrize("subject,text", SPAM)
def test_spam_samples_are_spam(subject, text, store):
    report = spamfilter.assess(text=text, subject=subject, store=store)
    assert report.verdict == "spam", report.signals
    assert all(s.text for s in report.signals)


@pytest.mark.parametrize("subject,text", HAM)
def test_false_positive_guard(subject, text, store):
    report = spamfilter.assess(text=text, subject=subject, store=store)
    assert report.verdict == "clean" and report.score == 0, report.signals


def test_provider_headers_and_sender_trust_contribute(store):
    msg = EmailMessage()
    msg["X-Spam-Flag"] = "YES"
    msg["X-Spam-Status"] = "Yes, score=12.3 required=5.0"
    alone = spamfilter.assess(text="Hallo", msg=msg, store=store)
    assert alone.verdict == "suspect"  # Urteil des Servers allein: Prüfung, kein Aussortieren
    report = spamfilter.assess(text="Hallo", msg=msg, trust_level="suspicious", store=store)
    assert {"provider_flag", "sender_suspicious"} <= {s.code for s in report.signals}
    assert report.verdict == "spam"


def test_tenant_settings_control_filter(store):
    config = spamfilter.SpamConfig.for_tenant({"spam_filter": {"enabled": False}})
    report = spamfilter.assess(text=SPAM[0][1], subject=SPAM[0][0], config=config, store=store)
    assert report.verdict == "clean" and report.enabled is False
    strict = spamfilter.SpamConfig.for_tenant({"spam_filter": {"threshold": 20, "suspect_threshold": 10}})
    assert spamfilter.assess(text="Viagra kaufen", config=strict, store=store).verdict == "spam"


def test_attachment_hook_is_called(store, monkeypatch):
    calls = []

    def classifier(attachment):
        calls.append(attachment["filename"])
        return [spamfilter.SpamSignal("nsfw_image", "Bild mit Erwachsenen-Inhalt", 80)]

    monkeypatch.setattr(spamfilter, "ATTACHMENT_CLASSIFIERS", [classifier])
    report = spamfilter.assess(text="Hallo", attachments=[{"filename": "bild.jpg"}], store=store)
    assert calls == ["bild.jpg"] and report.verdict == "spam"


# Ablauf: Spam überspringt das Modell, Freigabe ist protokolliert -----------------------
def test_spam_skips_llm_and_release_processes_normally(client, admin_headers, store, monkeypatch):
    calls = []
    from backend.app.llm import adapter

    original = adapter.LLMAdapter.complete_json

    async def counting(self, request):
        calls.append(request.context.get("stage"))
        return await original(self, request)

    monkeypatch.setattr(adapter.LLMAdapter, "complete_json", counting)
    use_case = client.get("/usecases", headers=admin_headers).json()[0]["slug"]
    subject, text = SPAM[0]
    response = client.post("/ingest", headers=admin_headers,
                           json={"use_case": use_case, "text": text, "subject": subject,
                                 "sender_email": "x@heisse-singles.example"})
    assert response.status_code in (200, 201, 202), response.text
    job_id = response.json()["job_id"]
    run_worker_until_idle()
    job = client.get(f"/jobs/{job_id}", headers=admin_headers).json()
    assert job["status"] == "spam" and calls == []
    assert job["spam"]["verdict"] == "spam" and job["spam"]["reasons"]
    assert job["deliveries"] == []
    # Normale Liste ohne Spam; eigene Ansicht mit status=spam
    assert job_id not in [j["id"] for j in client.get("/jobs", headers=admin_headers).json()["items"]]
    spam_view = client.get("/jobs", headers=admin_headers, params={"status": "spam"}).json()["items"]
    assert [j["id"] for j in spam_view] == [job_id]

    released = client.post(f"/review/{job_id}/not-spam", headers=admin_headers)
    assert released.status_code == 200 and released.json()["status"] == "queued"
    run_worker_until_idle()
    assert calls  # jetzt mit Sprachmodell
    assert client.get(f"/jobs/{job_id}", headers=admin_headers).json()["status"] != "spam"
    assert client.post(f"/review/{job_id}/not-spam", headers=admin_headers).status_code == 409
    with get_session() as session:
        entry = session.exec(select(AuditLog).where(AuditLog.action == "spam.released")).one()
        assert entry.target_id == str(job_id) or entry.target_id == job_id
        assert session.get(Job, job_id).status != JobStatus.SPAM


def test_tenant_spam_settings_endpoint(client, admin_headers):
    response = client.patch("/tenant/settings", headers=admin_headers,
                            json={"spam_filter": {"enabled": True, "threshold": 60, "suspect_threshold": 30},
                                  "url_allowlist": ["https://www.example.org/", "kunde.de"]})
    assert response.status_code == 200, response.text
    stored = response.json()["settings"]
    assert stored["spam_filter"]["threshold"] == 60 and stored["url_allowlist"] == ["kunde.de", "www.example.org"]
    bad = client.patch("/tenant/settings", headers=admin_headers,
                       json={"spam_filter": {"threshold": 30, "suspect_threshold": 50}})
    assert bad.status_code == 422
