"""Auslieferung der Oberflächen: Content-Security-Policy, Cache-Header, Proxy-Header, Image."""
from __future__ import annotations

import os
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urljoin, urlsplit

import pytest

ROOT = Path(__file__).resolve().parent.parent
DOCKER = ROOT / "docker" / "frontend"
TEMPLATE = (DOCKER / "default.conf.template").read_text()
HEADERS = (DOCKER / "security-headers.conf").read_text()

SH = shutil.which("sh")
needs_sh = pytest.mark.skipif(SH is None, reason="keine POSIX-Shell")


def csp(public_base_url: str, base_path: str) -> dict[str, list[str]]:
    env = {"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PUBLIC_BASE_URL": public_base_url, "BASE_PATH": base_path}
    out = subprocess.run([SH, "-c", '. "$1"; printf "%s" "$CSP_POLICY"', "sh", str(DOCKER / "csp.envsh")],
                         env=env, capture_output=True, text=True, timeout=10, check=True).stdout
    policy: dict[str, list[str]] = {}
    for directive in filter(None, (part.strip() for part in out.split(";"))):
        name, *sources = directive.split()
        policy[name] = sources
    return policy


def allowed(sources: list[str], url: str, page: str) -> bool:
    """Vereinfachte CSP-Prüfung (CSP Level 3) für die Quellen, die csp.envsh erzeugt."""
    target = urlsplit(url)
    origin = urlsplit(page)
    for source in sources:
        if source == "'self'":
            if (target.scheme, target.netloc) == (origin.scheme, origin.netloc):
                return True
            continue
        if source.startswith("'") or source.endswith(":"):
            continue
        expected = urlsplit(source)
        if (target.scheme, target.netloc) != (expected.scheme, expected.netloc):
            continue
        path = expected.path or "/"
        if path.endswith("/") and target.path.startswith(path) or target.path == path:
            return True
    return False


class Resources(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.scripts: list[str] = []
        self.styles: list[str] = []
        self.inline = False

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script":
            if attrs.get("src"):
                self.scripts.append(attrs["src"])
            else:
                self.inline = True
        if tag == "link" and attrs.get("rel") in ("stylesheet", "modulepreload"):
            (self.styles if attrs["rel"] == "stylesheet" else self.scripts).append(attrs["href"])
        if "style" in attrs or any(name.startswith("on") for name in attrs):
            self.inline = True


# So sieht index.html nach `BASE_PATH=/inbound/app/ npm run build` aus; davor fügt der äußere Proxy
# auf raum5.tech das Skript der Reichweitenmessung vor </head> ein.
BUILT_INDEX = """<!doctype html><html lang="de"><head><meta charset="utf-8" />
<title>Inbound Lab · Admin</title>
<script type="module" crossorigin src="/inbound/app/assets/index-BTnq2ld8.js"></script>
<link rel="stylesheet" crossorigin href="/inbound/app/assets/index-QQ0iFeVr.css">
<script defer src="/u/script.js" data-website-id="00000000-0000-0000-0000-000000000000"></script>
</head><body><div id="root"></div></body></html>"""


@needs_sh
def test_csp_lists_only_app_assets_and_analytics():
    policy = csp("https://raum5.tech/inbound/app", "/inbound/app/")
    app = "https://raum5.tech/inbound/app/"
    assert policy["script-src"] == [app + "assets/", app + "ziel/assets/", "https://raum5.tech/u/script.js"]
    assert policy["style-src"] == [app + "assets/", app + "ziel/assets/", app + "legal.css"]
    assert policy["font-src"] == [app + "assets/", app + "ziel/assets/"]
    assert policy["connect-src"] == [app + "api/", "https://raum5.tech/u/api/send"]
    assert policy["frame-ancestors"] == ["'none'"] and policy["object-src"] == ["'none'"]
    joined = " ".join(source for sources in policy.values() for source in sources)
    assert "unsafe" not in joined and "*" not in joined and "data:" not in policy["script-src"]


@needs_sh
def test_spa_and_injected_tracker_pass_the_csp():
    policy = csp("https://raum5.tech/inbound/app", "/inbound/app/")
    for page in ("https://raum5.tech/inbound/app/", "https://raum5.tech/inbound/app/einladung"):
        found = Resources()
        found.feed(BUILT_INDEX)
        assert not found.inline
        assert len(found.scripts) == 2 and found.styles
        for src in found.scripts:
            assert allowed(policy["script-src"], urljoin(page, src), page), src
        for href in found.styles:
            assert allowed(policy["style-src"], urljoin(page, href), page), href
        # API und Meldungen der Reichweitenmessung
        assert allowed(policy["connect-src"], urljoin(page, "/inbound/app/api/auth/me"), page)
        assert allowed(policy["connect-src"], urljoin(page, "/u/api/send"), page)
        # Anderes von derselben Domain bleibt draußen
        for other in ("/inbound/app/datenschutz.js", "/u/other.js", "/andere-app/assets/x.js"):
            assert not allowed(policy["script-src"], urljoin(page, other), page), other
        assert not allowed(policy["connect-src"], urljoin(page, "/andere-app/api/x"), page)
    # Demo-Zielsystem und Rechtstexte
    page = "https://raum5.tech/inbound/app/ziel/"
    assert allowed(policy["script-src"], urljoin(page, "/inbound/app/ziel/assets/index-x.js"), page)
    page = "https://raum5.tech/inbound/app/datenschutz"
    assert allowed(policy["style-src"], urljoin(page, "legal.css"), page)
    assert allowed(policy["font-src"], urljoin(page, "/inbound/app/assets/archivo-latin-x.woff2"), page)


@needs_sh
@pytest.mark.parametrize("url", ["", "localhost:5173", "javascript:alert(1)", "https://a.example/x y",
                                 "https://a.example/x';script-src *"])
def test_csp_falls_back_to_self(url):
    policy = csp(url, "/")
    for directive in ("script-src", "style-src", "font-src", "connect-src"):
        assert policy[directive] == ["'self'"], directive


@needs_sh
def test_csp_for_local_compose():
    policy = csp("http://localhost:5173", "/")
    assert policy["script-src"][0] == "http://localhost:5173/assets/"
    assert policy["connect-src"][0] == "http://localhost:5173/api/"


@needs_sh
def test_template_is_filled_like_the_nginx_entrypoint():
    policy_line = subprocess.run(
        [SH, "-c", '. "$1"; printf "%s" "$CSP_POLICY"', "sh", str(DOCKER / "csp.envsh")],
        env={"PATH": os.environ.get("PATH", "/usr/bin:/bin"), "PUBLIC_BASE_URL": "https://raum5.tech/inbound/app",
             "BASE_PATH": "/inbound/app/"}, capture_output=True, text=True, timeout=10, check=True).stdout
    env = {"TRUSTED_PROXY": "10.0.0.1/32", "CSP_POLICY": policy_line}
    filled = re.sub(r"\$\{(\w+)\}", lambda m: env.get(m.group(1), m.group(0)), TEMPLATE)
    assert "${" not in filled
    match = re.search(r'map \$scheme \$content_security_policy \{\s*default "([^"]+)";\s*\}', filled)
    assert match and match.group(1) == policy_line
    assert "add_header Content-Security-Policy $content_security_policy always;" in HEADERS


def test_api_proxy_drops_forwarded_host_port_prefix():
    api = re.search(r"location /api/ \{([^}]*)\}", TEMPLATE).group(1)
    for header in ("X-Forwarded-Host", "X-Forwarded-Port", "X-Forwarded-Prefix", "Forwarded", "X-Real-IP"):
        assert f'proxy_set_header {header} "";' in api, header


def test_html_is_never_cached_assets_forever():
    blocks = dict(re.findall(r"location ([^{]+?) \{([^}]*)\}", TEMPLATE))
    for location in ("= /datenschutz", "= /agb", "= /ziel", "/ziel/", "/"):
        assert 'add_header Cache-Control "no-store" always;' in blocks[location], location
    for location in ("/assets/", "/ziel/assets/"):
        assert "max-age=31536000, immutable" in blocks[location], location
    assert "no-cache" not in TEMPLATE


def test_image_and_build_context():
    dockerfile = (DOCKER / "Dockerfile").read_text()
    assert "FROM nginxinc/nginx-unprivileged:stable-alpine" in dockerfile
    assert "COPY --chmod=0755 docker/frontend/csp.envsh /docker-entrypoint.d/" in dockerfile
    assert re.search(r"/docker-entrypoint\.d/\d\d-[\w-]+\.envsh", dockerfile)  # .envsh wird eingelesen
    assert "ENV BASE_PATH=$BASE_PATH" in dockerfile
    compose = (ROOT / "docker-compose.yml").read_text()
    assert "PUBLIC_BASE_URL: ${LLM_PIPELINE_PUBLIC_BASE_URL:-http://localhost:5173}" in compose
    ignore = (ROOT / ".dockerignore").read_text().split()
    assert {"**/.env", "**/.env.*", "!**/.env.example"} <= set(ignore)
    assert ignore.index("!**/.env.example") > ignore.index("**/.env.*")
