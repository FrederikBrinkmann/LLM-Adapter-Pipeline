"""Text aus Vorlagen zusammensetzen, ohne die Positionen der eingesetzten Werte zu verlieren.

Eine Vorlage ist ein String mit Platzhaltern ``{slot}`` und optionalen Abschnitten ``[[ ... ]]``.
Ein optionaler Abschnitt entfällt, wenn einer seiner Platzhalter keinen Wert hat (fehlende Angabe).
Der Text entsteht als Folge von Teilen (Literal oder Wert). Rauschen (Tippfehler, HTML-Reste) trifft
nur Literale; deshalb bleiben die Offsets der PII-Spans exakt.
"""
from __future__ import annotations

import random
import re
from dataclasses import dataclass, field

PLACEHOLDER = re.compile(r"\{(\w+)\}")
OPTIONAL = re.compile(r"\[\[(.*?)\]\]", re.DOTALL)


@dataclass
class Slot:
    """Ein eingesetzter Wert. ``parts`` erlaubt Präfixe ohne PII, z. B. ("Montag, den ", None)."""

    text: str
    pii: str | None = None
    field: str | None = None  # Feld, dessen Gold-Wert damit im Text steht
    prefix: str = ""

    @property
    def parts(self) -> list[tuple[str, str | None]]:
        return [(self.prefix, None), (self.text, self.pii)] if self.prefix else [(self.text, self.pii)]


@dataclass
class Part:
    text: str
    kind: str  # "lit" oder "val"
    pii: str | None = None


@dataclass
class Doc:
    parts: list[Part] = field(default_factory=list)
    mentioned: set[str] = field(default_factory=set)  # Felder, deren Wert im Text steht

    def lit(self, text: str) -> "Doc":
        if text:
            self.parts.append(Part(text, "lit"))
        return self

    def val(self, text: str, pii: str | None = None, field_name: str | None = None) -> "Doc":
        if text:
            self.parts.append(Part(text, "val", pii))
            if field_name:
                self.mentioned.add(field_name)
        return self

    def extend(self, other: "Doc") -> "Doc":
        self.parts.extend(other.parts)
        self.mentioned |= other.mentioned
        return self

    def render(self) -> tuple[str, list[dict]]:
        text, spans, pos = [], [], 0
        for part in self.parts:
            if part.pii and part.text.strip():
                lead = len(part.text) - len(part.text.lstrip())
                trail = len(part.text.rstrip())
                spans.append({"type": part.pii, "start": pos + lead, "end": pos + trail,
                              "value": part.text[lead:trail]})
            text.append(part.text)
            pos += len(part.text)
        full = "".join(text)
        return full, merge_address_spans(spans, full)


def merge_address_spans(spans: list[dict], text: str) -> list[dict]:
    """Benachbarte ADRESSE-Spans (Straße, PLZ, Ort), nur durch Komma/Leerzeichen getrennt, zusammenfassen."""
    merged: list[dict] = []
    for span in sorted(spans, key=lambda s: s["start"]):
        prev = merged[-1] if merged else None
        if (prev and prev["type"] == span["type"] == "ADRESSE"
                and re.fullmatch(r"[ ,]{0,3}\n?", text[prev["end"]:span["start"]])
                and "\n" not in text[prev["end"]:span["start"]]):
            prev["end"] = span["end"]
            prev["value"] = text[prev["start"]:prev["end"]]
        else:
            merged.append(dict(span))
    return merged


def fill(template: str, slots: dict[str, Slot | None]) -> Doc:
    """Setzt Slots in eine Vorlage ein. Fehlende Slots in Pflichtabschnitten sind ein Vorlagenfehler."""

    def keep(match: re.Match) -> str:
        names = PLACEHOLDER.findall(match.group(1))
        return match.group(1) if all(slots.get(n) is not None for n in names) else "\x00"

    resolved = OPTIONAL.sub(keep, template)
    # entfernte Abschnitte samt überzähligem Leerraum
    resolved = re.sub(r"[ \t]*\x00[ \t]*", " ", resolved)
    resolved = re.sub(r" +([,.;:!?])", r"\1", resolved)
    resolved = re.sub(r"\n +", "\n", resolved)
    resolved = re.sub(r"[ \t]+\n", "\n", resolved)
    resolved = re.sub(r"\n{3,}", "\n\n", resolved)
    doc = Doc()
    pos = 0
    for m in PLACEHOLDER.finditer(resolved):
        doc.lit(resolved[pos:m.start()])
        slot = slots.get(m.group(1))
        if slot is None:
            raise KeyError(f"Platzhalter {{{m.group(1)}}} ohne Wert außerhalb eines optionalen Abschnitts")
        for text, pii in slot.parts:
            doc.val(text, pii, slot.field)
        pos = m.end()
    doc.lit(resolved[pos:])
    return doc


# --- Rauschen ---------------------------------------------------------------------------------------
_KEYBOARD_NEIGHBOURS = {"a": "sq", "e": "wr", "i": "uo", "n": "bm", "r": "et", "s": "ad", "t": "rz", "u": "zi",
                        "h": "gj", "l": "kö", "c": "xv", "d": "sf", "g": "fh", "m": "n", "o": "ip"}


def typo(word: str, rng: random.Random) -> str:
    if len(word) < 4 or not word.isalpha():
        return word
    i = rng.randint(1, len(word) - 2)
    kind = rng.choice(["swap", "drop", "double", "neighbour"])
    if kind == "swap":
        return word[:i] + word[i + 1] + word[i] + word[i + 2:]
    if kind == "drop":
        return word[:i] + word[i + 1:]
    if kind == "double":
        return word[:i] + word[i] + word[i:]
    near = _KEYBOARD_NEIGHBOURS.get(word[i].lower())
    return word[:i] + (rng.choice(near) if near else word[i]) + word[i + 1:]


def add_typos(doc: Doc, rng: random.Random, rate: float) -> None:
    if rate <= 0:
        return
    for part in doc.parts:
        if part.kind != "lit":
            continue
        part.text = re.sub(r"[A-Za-zÄÖÜäöüß]{4,}", lambda m: typo(m.group(0), rng) if rng.random() < rate else m.group(0),
                           part.text)


def add_html_remnants(doc: Doc, rng: random.Random) -> None:
    for part in doc.parts:
        if part.kind != "lit":
            continue
        part.text = re.sub(r"\n", lambda m: rng.choice(["<br>\n", "\n", "<br />\n", "</p>\n<p>"]), part.text)
        part.text = re.sub(r"(?<=\w) (?=\w)", lambda m: "&nbsp;" if rng.random() < 0.03 else " ", part.text)
    doc.parts.insert(0, Part(rng.choice(["<div>", '<div dir="ltr">', "<html><body>", "<p>"]), "lit"))
    doc.parts.append(Part(rng.choice(["</div>", "</body></html>", "</p>"]), "lit"))


def quote(doc: Doc, prefix: str = "> ") -> Doc:
    """Zitierte Mail: jede Zeile mit '> ' beginnen, Spans bleiben erhalten."""
    out = Doc(mentioned=set())  # Werte in Zitaten gelten nicht als Gold
    out.lit(prefix)
    for part in doc.parts:
        pieces = part.text.split("\n")
        for i, piece in enumerate(pieces):
            if i:
                out.lit("\n" + prefix)
            if piece:
                out.parts.append(Part(piece, part.kind, part.pii))
    return out
