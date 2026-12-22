"""Rechtstexte und Auslieferung: statisch, ohne Anmeldung, ohne Skripte."""
from __future__ import annotations

import re
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
PUBLIC = ROOT / "frontend" / "public"
NGINX = ROOT / "docker" / "frontend" / "default.conf.template"
HEADERS = ROOT / "docker" / "frontend" / "security-headers.conf"


class Collector(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.tags: list[tuple[str, dict]] = []
        self.text: list[str] = []

    def handle_starttag(self, tag, attrs):
        self.tags.append((tag, dict(attrs)))

    def handle_data(self, data):
        self.text.append(data)


def parse(name: str) -> Collector:
    parser = Collector()
    parser.feed((PUBLIC / name).read_text(encoding="utf-8"))
    return parser


@pytest.mark.parametrize("name", ["datenschutz.html", "agb.html"])
def test_pages_are_static_without_scripts(name):
    page = parse(name)
    tags = [t for t, _ in page.tags]
    assert "script" not in tags and "iframe" not in tags and "form" not in tags
    for tag, attrs in page.tags:
        assert "style" not in attrs, tag  # CSP: keine Inline-Styles
        assert not any(key.startswith("on") for key in attrs), tag
        href = attrs.get("href") or attrs.get("src") or ""
        # Interne Links relativ (funktionieren unter /inbound/app/ und unter /), externe nur https/mailto
        assert not href.startswith("/"), href
        if ":" in href:
            assert href.startswith(("https://", "mailto:")), href
    hrefs = {a.get("href") for t, a in page.tags if t == "a"}
    assert {"https://raum5.tech/impressum", "https://raum5.tech/datenschutz"} <= hrefs
    assert ("link", {"rel": "stylesheet", "href": "legal.css"}) in page.tags
    assert (PUBLIC / "legal.css").exists()


def test_privacy_notice_contents():
    page = parse("datenschutz.html")
    assert ("a", {"href": "https://raum5.tech/auth/realms/kunden/account"}) in page.tags
    text = " ".join(page.text)
    text = re.sub(r"\s+", " ", text)
    for needed in [
        "Datenschutzhinweise für Inbound Lab",
        "Martin Brucker und Frederik Brinkmann", "Feldstraße 38", "24105 Kiel",
        "Keycloak", "sub", "Google",
        "eigenen Server", "Kiel",
        "simulierten Modell", "Auftragsverarbeitung",
        "keine Postfächer (IMAP)", "verschickt keine E-Mails",
        "nur lesend abgerufen", "nie automatisch", "außerhalb der EU", "keinen Angemessenheitsbeschluss",
        "ilab_session", "ilab_oidc", "keine Analyse- oder Tracking-Dienste",
        "Reverse Proxy", "14 Tagen",
        "30 Tage", "180 Tagen", "90 Tage",
        "Konto und Daten löschen", "Kontoverwaltung",
        "Version der Bedingungen und Zeitpunkt deiner Zustimmung",
        "Art. 15", "Art. 21", "ULD", "Holstenstraße 98",
        "Art. 6 Abs. 1 lit. b", "Art. 6 Abs. 1 lit. f",
        "Webanalyse mit Umami", "keine Cookies", "Do Not Track", "nicht gespeichert",
        "ohne URL-Parameter und ohne Sprungmarke", "13 Monaten",
        "Datensicherungen", "restic", "7 tägliche, 5 wöchentliche und 12 monatliche",
        "Mail-Inhalte, daraus erkannte Daten (Extraktionen), Zustellungen, Korrekturen und das Protokoll werden nicht gesichert",
        "erneut", "nach 7 Tagen",
        "Stand: 23. Dezember 2026",
    ]:
        assert needed in text.replace("\xa0", " "), needed


def test_terms_contents():
    text = re.sub(r"\s+", " ", " ".join(parse("agb.html").text)).replace("\xa0", " ")
    for needed in [
        "Nutzungsbedingungen für den Inbound-Lab-Prototyp", "Stand: 22. Dezember 2026",
        "Martin Brucker und Frederik Brinkmann",
        "kostenlos", "Unternehmer", "kein Service Level Agreement",
        "keine echten personenbezogenen Daten", "Kontingente", "200 Vorgänge pro Tag",
        "Einladungen", "7 Tage", "30 Tage", "90 Tage", "180 Tagen",
        "Haftung", "Vorsatz und grober Fahrlässigkeit", "Produkthaftungsgesetz",
        "Kündigung", "UN-Kaufrechts", "Kiel",
    ]:
        assert needed in text, needed


@pytest.mark.parametrize("name", ["datenschutz.html", "agb.html"])
def test_provider_is_not_a_company(name):
    source = (PUBLIC / name).read_text(encoding="utf-8")
    assert "GbR" not in source
    assert "Brucker &amp; Frederik" not in source


def test_nginx_serves_legal_pages_without_backend():
    conf = NGINX.read_text()
    assert re.search(r"location = /datenschutz \{[^}]*try_files /datenschutz\.html", conf)
    assert re.search(r"location = /agb \{[^}]*try_files /agb\.html", conf)
    assert "location = /health" in conf and "location /ziel/" in conf
    assert "proxy_pass http://backend:8000/;" in conf
    assert "ticket_service" not in conf  # das Demo-Zielsystem ist nie direkt erreichbar
    assert "set_real_ip_from ${TRUSTED_PROXY};" in conf
    assert "proxy_set_header X-Forwarded-For $remote_addr;" in conf
    # Jede location mit eigenen Headern bindet die Sicherheits-Header ein
    for block in re.findall(r"location[^{]*\{([^}]*)\}", conf):
        if "add_header" in block:
            assert "security-headers.conf" in block, block


def test_security_headers():
    conf = HEADERS.read_text()
    # Die CSP selbst prüft tests/test_frontend_container.py (csp.envsh)
    assert "Content-Security-Policy $content_security_policy" in conf
    assert "X-Content-Type-Options" in conf and "Referrer-Policy" in conf


def test_spa_has_no_external_requests_and_no_token_storage():
    index = (ROOT / "frontend" / "index.html").read_text()
    assert "googleapis" not in index and "<script" in index
    api = (ROOT / "frontend" / "src" / "api.ts").read_text()
    assert "Authorization" not in api and "ilab.token" not in api
    assert "X-Requested-With" in api
    for path in (ROOT / "frontend" / "src").rglob("*.tsx"):
        source = path.read_text()
        assert "localStorage" not in source or path.name == "api.ts", path
    hint = "Prototyp – bitte keine echten personenbezogenen Daten eingeben"
    assert hint in (ROOT / "frontend" / "src" / "components" / "Legal.tsx").read_text()


def test_invite_page_sends_no_referrer():
    conf = NGINX.read_text()
    block = re.search(r"map \$request_uri \$referrer_policy \{([^}]*)\}", conf).group(1)
    rules = dict(re.findall(r'^\s*(\S+)\s+"([^"]+)";', block, re.M))
    assert rules["default"] == "strict-origin-when-cross-origin"
    pattern = next(key for key, value in rules.items() if value == "no-referrer")
    regex = re.compile(pattern.lstrip("~"))
    for path in ("/einladung", "/einladung/altes-token", "/einladung?x=1"):
        assert regex.match(path), path
    for path in ("/einladungen", "/usecases", "/"):
        assert not regex.match(path), path
    assert "Referrer-Policy $referrer_policy" in HEADERS.read_text()
    # Die SPA schickt API-Anfragen mit eigener Policy, sonst wäre Origin bei POST „null“
    root = PUBLIC.parent
    # Ein <meta name="referrer"> würde die Policy aus dem Header wieder überschreiben
    assert 'name="referrer"' not in (root / "index.html").read_text()
    assert 'referrerPolicy: "same-origin"' in (root / "src" / "api.ts").read_text()
    assert 'referrerPolicy: "same-origin"' in (root.parent / "ticket_frontend" / "src" / "api.ts").read_text()
