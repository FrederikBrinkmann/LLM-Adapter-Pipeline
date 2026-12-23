"""Bereinigung vor dem Sprachmodell: versteckte Inhalte entfernen, Unicode vereinheitlichen.

Das Modell soll genau das sehen, was ein Mensch in der Mail sieht. Entfernt werden:

- in HTML: Kommentare, <script>/<style>/<head>/<template>, Elemente mit display:none,
  visibility:hidden, Schriftgröße 0, Deckkraft 0, Höhe/Breite 0 mit overflow:hidden, das Attribut
  hidden sowie Text in der Hintergrundfarbe (gleiche Farbe oder weiß auf weißem Grund);
- im Text: unsichtbare Zeichen (Breite null, Richtungssteuerung, Tag-Zeichen U+E0000 ff.),
  Steuerzeichen, weiche Trennstriche; Zeichen aus Kompatibilitätsblöcken (Vollbreite, mathematische
  Buchstaben, eingekreiste Ziffern, Ligaturen, besondere Leerzeichen) werden nach NFKC umgewandelt;
  lange Leerraum-Folgen werden gekürzt.

Was entfernt wurde, wird nur gezählt (Art und Anzahl), nie mit Inhalt gespeichert.
"""
from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import dataclass, field
from html.parser import HTMLParser

MAX_HTML_CHARS = 1_000_000
HIDDEN_KEEP_CHARS = 20_000

# Unsichtbare Zeichen nach Art
_ZERO_WIDTH = {0x200B, 0x200C, 0x200D, 0x2060, 0x2061, 0x2062, 0x2063, 0x2064, 0xFEFF, 0x180E}
_BIDI = {0x200E, 0x200F, *range(0x202A, 0x202F), *range(0x2066, 0x206A), 0x061C}
_TAGS = range(0xE0000, 0xE0080)
_SOFT = {0x00AD, 0x034F, 0x115F, 0x1160, 0x3164, 0xFFA0}
_KEEP_CONTROL = {"\n", "\t"}
# Blöcke, in denen NFKC nur die Form vereinheitlicht (keine Bedeutung ändert)
_NFKC_RANGES = (
    (0xFF01, 0xFF5E),  # Vollbreite ASCII
    (0x1D400, 0x1D7FF),  # mathematische Buchstaben und Ziffern
    (0x2460, 0x24FF),  # eingekreiste Ziffern und Buchstaben
    (0xFB00, 0xFB06),  # Ligaturen ff, fi, fl ...
    (0x2000, 0x200A),  # besondere Leerzeichen
    (0x00A0, 0x00A0),
    (0x202F, 0x202F),
    (0x205F, 0x205F),
    (0x3000, 0x3000),
)
_LONG_SPACES = re.compile(r"[ \t]{20,}")
_MANY_LINES = re.compile(r"\n[ \t]*(?:\n[ \t]*){4,}")
_SPACES = re.compile(r"[ \t]+")
_BLANK_LINES = re.compile(r"\n\s*\n+")

HIDDEN_SIGNALS = ("hidden_element", "html_comment", "tag_characters", "bidi_control", "zero_width")


@dataclass
class Sanitized:
    text: str
    removed: dict[str, int] = field(default_factory=dict)
    links: list[str] = field(default_factory=list)  # Link-Ziele aus HTML (für Spam- und Linkprüfung)
    # Versteckter Text (nur für die Prüfung auf Anweisungen, wird nie gespeichert oder geloggt)
    hidden_text: str = field(default="", repr=False)

    def merge(self, other: dict[str, int]) -> None:
        for key, value in other.items():
            self.removed[key] = self.removed.get(key, 0) + value


def _nfkc_safe(code: int) -> bool:
    return any(lo <= code <= hi for lo, hi in _NFKC_RANGES)


_INVISIBLE = frozenset({*_ZERO_WIDTH, *_BIDI, *_TAGS, *_SOFT})


def strip_invisible(text: str) -> str:
    """Nur unsichtbare Zeichen entfernen (Nullbreite, Richtungswechsel, Tag-Zeichen, Füllzeichen), Format bleibt.

    Für ausgehende Texte: Prüfer sehen solche Zeichen im Entwurf nicht."""
    return "".join(c for c in text or "" if ord(c) not in _INVISIBLE)


def sanitize_text(text: str) -> Sanitized:
    """Unicode-Bereinigung für jeden Text, der ans Modell geht (Mail-Text, Betreff, API-Eingang)."""
    counts: Counter[str] = Counter()
    out: list[str] = []
    for char in text or "":
        code = ord(char)
        if code in _ZERO_WIDTH:
            counts["zero_width"] += 1
        elif code in _BIDI:
            counts["bidi_control"] += 1
        elif code in _TAGS:
            counts["tag_characters"] += 1
        elif code in _SOFT:
            counts["invisible_filler"] += 1
        elif char == "\r":
            continue
        elif unicodedata.category(char) in ("Cc", "Cs", "Co") and char not in _KEEP_CONTROL:
            counts["control_characters"] += 1
        elif _nfkc_safe(code):
            replacement = unicodedata.normalize("NFKC", char)
            if replacement != char:
                counts["unicode_normalized"] += 1
            out.append(replacement)
        else:
            out.append(char)
    cleaned = unicodedata.normalize("NFC", "".join(out))
    if _LONG_SPACES.search(cleaned) or _MANY_LINES.search(cleaned):
        counts["excessive_whitespace"] += 1
    lines = [_SPACES.sub(" ", line).strip() for line in cleaned.split("\n")]
    cleaned = _BLANK_LINES.sub("\n\n", "\n".join(lines)).strip()
    return Sanitized(cleaned, dict(counts))


def sanitize_line(text: str | None) -> str | None:
    """Für einzeilige Angaben (Betreff, Name): bereinigt, ohne Zeilenumbrüche."""
    if text is None:
        return None
    return " ".join(sanitize_text(text).text.split())


# HTML --------------------------------------------------------------------------------------
_VOID = {"area", "base", "br", "col", "embed", "hr", "img", "input", "link", "meta", "param", "source", "track", "wbr"}
_SKIP = {"script", "style", "head", "template", "title", "noembed", "object", "iframe", "svg"}
_BLOCK = {"p", "div", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "ul", "ol", "blockquote", "section",
          "article", "header", "footer", "pre", "dd", "dt"}
_WHITE = {"#fff", "#ffffff", "white", "rgb(255,255,255)", "rgba(255,255,255,1)", "#fefefe", "#fdfdfd"}
_ZERO_SIZE = re.compile(r"^(?:0+(?:\.0+)?)(?:px|pt|em|rem|%)?$")


def _style(value: str) -> dict[str, str]:
    result = {}
    for part in value.split(";"):
        if ":" in part:
            key, _, val = part.partition(":")
            result[key.strip().lower()] = re.sub(r"\s+", "", val.strip().lower()).replace("!important", "")
    return result


def _color(value: str | None) -> str | None:
    if not value:
        return None
    value = value.strip().lower()
    if re.fullmatch(r"#[0-9a-f]{3}", value):
        value = "#" + "".join(c * 2 for c in value[1:])
    return value


class _Visible(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        # Stapel: (Tag, versteckt, geltende Hintergrundfarbe); geerbte Werte stehen im Eintrag, damit
        # jeder Schritt konstant bleibt (auch bei tausendfach verschachteltem HTML)
        self.stack: list[tuple[str, bool, str | None]] = []
        self.counts: Counter[str] = Counter()
        self.links: list[str] = []
        self.hidden: list[str] = []
        self.hidden_chars = 0

    def _keep_hidden(self, text: str) -> None:
        if self.hidden_chars < HIDDEN_KEEP_CHARS:
            self.hidden.append(text[: HIDDEN_KEEP_CHARS - self.hidden_chars])
            self.hidden_chars += len(text)

    def _hidden(self) -> bool:
        return bool(self.stack) and self.stack[-1][1]

    def _background(self) -> str | None:
        return self.stack[-1][2] if self.stack else None

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        tag = tag.lower()
        if tag == "br" or (tag in _BLOCK and not self._hidden()):
            self.parts.append("\n")
        if tag in _VOID:
            return
        attr = {k.lower(): (v or "") for k, v in attrs}
        if tag == "a" and attr.get("href") and len(self.links) < 500:
            self.links.append(attr["href"].strip()[:2000])
        style = _style(attr.get("style", ""))
        background = _color(style.get("background-color") or style.get("background") or attr.get("bgcolor"))
        color = _color(style.get("color") or attr.get("color"))
        hidden_here = (
            "hidden" in attr
            or style.get("display") == "none"
            or style.get("visibility") in ("hidden", "collapse")
            or bool(_ZERO_SIZE.match(style.get("font-size", "x")))
            or style.get("opacity") in ("0", "0.0", "0%")
            or (style.get("overflow") == "hidden" and (_ZERO_SIZE.match(style.get("max-height", "x") or "x")
                                                     or _ZERO_SIZE.match(style.get("height", "x") or "x")
                                                     or _ZERO_SIZE.match(style.get("width", "x") or "x")))
        )
        effective_bg = background or self._background()
        if color and not hidden_here:
            if effective_bg and color == effective_bg:
                hidden_here = True
            elif effective_bg is None and color in _WHITE:
                hidden_here = True  # weiß auf (vermutlich) weißem Grund
        skip = tag in _SKIP
        if skip:
            self.counts["script_style"] += 1
        elif hidden_here and not self._hidden():
            self.counts["hidden_element"] += 1
        self.stack.append((tag, self._hidden() or hidden_here or skip, effective_bg))

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag.lower() == "br":
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        tag = tag.lower()
        # Nur die letzten Ebenen durchsuchen: ein schließendes Tag ohne Gegenstück bleibt billig
        for index in range(len(self.stack) - 1, max(-1, len(self.stack) - 65), -1):
            if self.stack[index][0] == tag:
                del self.stack[index:]
                break
        if tag in _BLOCK and not self._hidden():
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if self._hidden():
            if data.strip():
                self.counts["hidden_text_chars"] += len(data.strip())
                if not (self.stack and self.stack[-1][0] in _SKIP):
                    self._keep_hidden(data)
            return
        self.parts.append(data)

    def handle_comment(self, data: str) -> None:
        text = data.strip()
        # Bedingte Kommentare von Outlook ([if mso]) sind kein versteckter Text
        if text and not text.lower().startswith(("[if", "[endif")):
            self.counts["html_comment"] += 1
            self._keep_hidden(text)


def sanitize_html(html: str) -> Sanitized:
    """Sichtbarer Text einer HTML-Mail, danach dieselbe Unicode-Bereinigung wie für Text."""
    parser = _Visible()
    try:
        parser.feed(html[:MAX_HTML_CHARS])
        parser.close()
    except (AssertionError, ValueError):  # kaputtes HTML: was bis dahin gelesen wurde, zählt
        pass
    counts = dict(parser.counts)
    # Leerraum aus der HTML-Struktur (Einrückung, Blöcke) ist kein Hinweis auf versteckten Text
    visible = _BLANK_LINES.sub("\n\n", "\n".join(_SPACES.sub(" ", line).strip() for line in "".join(parser.parts).split("\n")))
    result = sanitize_text(visible)
    result.merge(counts)
    result.links = parser.links
    result.hidden_text = sanitize_text(" ".join(parser.hidden)).text if parser.hidden else ""
    return result


def hidden_content(removed: dict[str, int]) -> bool:
    """Gab es Inhalte, die ein Mensch nicht sieht, das Modell aber gesehen hätte?"""
    return any(removed.get(key) for key in HIDDEN_SIGNALS)


__all__ = ["HIDDEN_SIGNALS", "Sanitized", "hidden_content", "sanitize_html", "sanitize_line", "sanitize_text",
           "strip_invisible"]
