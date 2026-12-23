"""Zitierten Verlauf und lange Signaturen vor dem Sprachmodell abschneiden.

Antworten enthalten oft den ganzen früheren Verlauf ("Am … schrieb …", "On … wrote:", ">"-Zeilen,
Outlook-Köpfe "-----Ursprüngliche Nachricht-----" oder "Von: … Gesendet: …"). Das kostet Tokens und
verwirrt das Modell (Werte aus alten Mails). Abgeschnitten wird nur, was sicher Verlauf ist;
weitergeleitete Nachrichten bleiben stehen, weil sie oft der eigentliche Inhalt sind.

Signaturen nach der Standard-Trennzeile "-- " werden auf die ersten Zeilen gekürzt (Name und
Telefon bleiben, Rechtstexte und Werbung fallen weg).

Gespeichert wird immer der volle Text (job.input_text); der gekürzte Text geht ans Modell und ist
die Grundlage für Belegstellen.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

MIN_REMAINING = 20  # bleibt weniger übrig, wird nichts abgeschnitten
SIGNATURE_KEEP_LINES = 4

_ATTRIBUTION = re.compile(
    r"^\s{0,10}(?:am|on|le|el|il)\b[^\n]{0,200}\b(?:schrieb|wrote|a écrit|escribió|ha scritto)\b[^\n]{0,200}:\s*$",
    re.IGNORECASE)
_ATTRIBUTION_START = re.compile(r"^\s{0,10}(?:am|on)\s+\S", re.IGNORECASE)
_ATTRIBUTION_END = re.compile(r"\b(?:schrieb|wrote)\b[^\n]{0,200}:\s*$", re.IGNORECASE)
_ORIGINAL = re.compile(r"^\s{0,10}-{2,}\s{0,5}(?:ursprüngliche nachricht|original message|originalnachricht)\s{0,5}-{2,}",
                       re.IGNORECASE)
_HEADER_FROM = re.compile(r"^\s{0,10}\*{0,2}(?:von|from)\s{0,3}:\*{0,2}\s", re.IGNORECASE)
_HEADER_SENT = re.compile(r"^\s{0,10}\*{0,2}(?:gesendet|sent|datum|date)\s{0,3}:\*{0,2}\s", re.IGNORECASE)
_MOBILE = re.compile(r"^\s{0,10}(?:gesendet von meinem|von meinem \S+ gesendet|sent from my)\b", re.IGNORECASE)


@dataclass
class Trimmed:
    text: str
    quoted_chars: int = 0
    signature_chars: int = 0

    @property
    def changed(self) -> bool:
        return bool(self.quoted_chars or self.signature_chars)


def _history_start(lines: list[str]) -> int | None:
    """Index der ersten Zeile, ab der nur noch Verlauf folgt."""
    for i, line in enumerate(lines):
        if _ORIGINAL.match(line) or _ATTRIBUTION.match(line):
            return i
        # Gmail bricht die Einleitung um: "Am Mo., 1. Jan. 2026 um 10:00 Uhr schrieb Kim <\nkim@x.de>:"
        if _ATTRIBUTION_START.match(line) and i + 1 < len(lines) and _ATTRIBUTION_END.search(lines[i + 1]) \
                and len(line) + len(lines[i + 1]) < 300:
            return i
        if _HEADER_FROM.match(line) and any(_HEADER_SENT.match(n) for n in lines[i + 1:i + 3]):
            return i
    return None


def trim(text: str) -> Trimmed:
    original = text or ""
    lines = original.split("\n")
    quoted = 0
    start = _history_start(lines)
    if start is not None:
        quoted += len("\n".join(lines[start:]))
        lines = lines[:start]
    kept = []
    for line in lines:
        if line.lstrip().startswith(">") or _MOBILE.match(line):
            quoted += len(line) + 1
            continue
        kept.append(line)
    signature = 0
    for i, line in enumerate(kept):
        if line.rstrip() == "--" or line == "-- ":
            rest = [x for x in kept[i + 1:] if x.strip()]
            if len(rest) > SIGNATURE_KEEP_LINES:
                signature = len("\n".join(rest[SIGNATURE_KEEP_LINES:]))
                kept = kept[:i + 1] + rest[:SIGNATURE_KEEP_LINES]
            break
    result = re.sub(r"\n{3,}", "\n\n", "\n".join(kept)).strip()
    if len(result) < MIN_REMAINING or not (quoted or signature):
        return Trimmed(original)
    return Trimmed(result, quoted, signature)


__all__ = ["Trimmed", "trim"]
