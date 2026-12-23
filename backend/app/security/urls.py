"""Links und Domains aus Mailtext finden, auch verschleiert (hxxp, example[.]com, Punycode)."""
from __future__ import annotations

import re
from urllib.parse import urlsplit

MAX_URLS = 500
_DEOBFUSCATE = (
    (re.compile(r"\[\s*(?:\.|dot|punkt)\s*\]|\(\s*(?:\.|dot|punkt)\s*\)|\{\s*(?:\.|dot)\s*\}", re.I), "."),
    (re.compile(r"\bh(?:xx|\*\*|tt)p(s?)\s*(?:\[:\]|:)\s*//", re.I), r"http\1://"),
)
_URL = re.compile(r"\b(?:https?://|www\.)[^\s<>\"'()\[\]{}]{1,500}", re.I)
_BARE = re.compile(r"(?<![@\w.-])((?:[a-z0-9¡-￿](?:[a-z0-9¡-￿-]{0,61}[a-z0-9¡-￿])?\.){1,8}"
                   r"(?:[a-z]{2,24}|xn--[a-z0-9-]{1,59}))(?=[/\s,;:!?)]|$)", re.I)
_TLD_HINT = re.compile(r"\.(?:com|net|org|de|info|biz|io|ru|cn|top|xyz|club|site|online|shop|app|ly|me|co|at|ch|eu|"
                       r"tk|ml|ga|cf|gq|link|click|live|ws|cc|su|pw|win|bid|loan|work|vip|fun|icu|xn--[a-z0-9-]+)$", re.I)
SHORTENERS = frozenset({
    "bit.ly", "tinyurl.com", "t.co", "goo.gl", "ow.ly", "is.gd", "cutt.ly", "rebrand.ly", "shorturl.at", "s.id",
    "buff.ly", "tiny.cc", "rb.gy", "t.ly", "bl.ink", "short.io", "v.gd", "lnkd.in", "shorte.st", "adf.ly",
})


def deobfuscate(text: str) -> str:
    for pattern, replacement in _DEOBFUSCATE:
        text = pattern.sub(replacement, text)
    return text


def normalize_domain(host: str) -> str | None:
    host = host.strip().strip(".").lower().split(":", 1)[0]
    if host.startswith("www."):
        host = host[4:]
    if not host or "." not in host or len(host) > 253:
        return None
    try:
        return host.encode("idna").decode("ascii") if not host.isascii() else host
    except UnicodeError:
        return None


def extract_urls(text: str, links: list[str] | None = None) -> list[str]:
    """Adressen aus Text und (bei HTML) aus Link-Zielen, ohne Doppelte, höchstens MAX_URLS."""
    found: list[str] = []
    seen: set[str] = set()
    clean = deobfuscate(text or "")
    for candidate in [*(links or []), *(m.group(0) for m in _URL.finditer(clean))]:
        url = candidate.strip().rstrip(".,;:!?")
        if url.lower().startswith("www."):
            url = "http://" + url
        if url not in seen and url.lower().startswith(("http://", "https://")):
            seen.add(url)
            found.append(url)
        if len(found) >= MAX_URLS:
            break
    return found


def url_domains(urls: list[str]) -> list[str]:
    out: list[str] = []
    for url in urls:
        try:
            host = urlsplit(url).hostname or ""
        except ValueError:
            continue
        domain = normalize_domain(host)
        if domain and domain not in out:
            out.append(domain)
    return out


def text_domains(text: str) -> list[str]:
    """Domains ohne http:// im Text (z. B. "besuchen Sie example[.]com"), nur mit bekannter Endung."""
    out: list[str] = []
    for match in _BARE.finditer(deobfuscate(text or "")[:200_000]):
        domain = normalize_domain(match.group(1))
        if domain and _TLD_HINT.search(domain) and domain not in out:
            out.append(domain)
        if len(out) >= MAX_URLS:
            break
    return out


def parents(domain: str) -> list[str]:
    """example.co.uk -> [example.co.uk, co.uk]; die Prüfung je Liste übernimmt der Aufrufer."""
    labels = domain.split(".")
    return [".".join(labels[i:]) for i in range(len(labels) - 1)]


__all__ = ["MAX_URLS", "SHORTENERS", "deobfuscate", "extract_urls", "normalize_domain", "parents", "text_domains",
           "url_domains"]
