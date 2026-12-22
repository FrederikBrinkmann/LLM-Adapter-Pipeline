"""Prüft, ob ein Zitat des Modells wirklich in der Mail steht, und liefert die Stelle.

Mail und Zitat kommen von außen (das Zitat über das Modell, das sich per Mailtext steuern lässt).
Deshalb ist jeder Schritt linear oder fest begrenzt: keine regulären Ausdrücke aus dem Zitat,
die unscharfe Suche nur an wenigen Ankerstellen und nur für kurze Zitate.
"""
from __future__ import annotations

import re
from bisect import bisect_right
from difflib import SequenceMatcher
from functools import lru_cache

MIN_FUZZY_RATIO = 0.85
MAX_EVIDENCE = 1_000  # längere Zitate nur wörtlich suchen
MAX_FUZZY_EVIDENCE = 300
MAX_FUZZY_CANDIDATES = 12
_TOKEN = re.compile(r"\S+")


@lru_cache(maxsize=4)
def _collapsed(text: str) -> tuple[str, list[int], list[int]]:
    """Text in Kleinbuchstaben, Leerraum zu je einem Leerzeichen zusammengefasst.

    Liefert dazu je Wort den Anfang im zusammengefassten und im Originaltext.
    """
    starts_c: list[int] = []
    starts_o: list[int] = []
    parts: list[str] = []
    pos = 0
    for match in _TOKEN.finditer(text):
        word = match.group(0).lower()
        starts_c.append(pos)
        starts_o.append(match.start())
        parts.append(word)
        pos += len(word) + 1
    return " ".join(parts), starts_c, starts_o


def _to_original(index_c: int, starts_c: list[int], starts_o: list[int]) -> int:
    k = max(bisect_right(starts_c, index_c) - 1, 0)
    return starts_o[k] + (index_c - starts_c[k])


def _span(start_c: int, end_c: int, starts_c: list[int], starts_o: list[int]) -> tuple[int, int]:
    return _to_original(start_c, starts_c, starts_o), _to_original(end_c - 1, starts_c, starts_o) + 1


def _anchors(needle: str) -> list[str]:
    words = sorted({w for w in needle.split(" ") if len(w) >= 4}, key=len, reverse=True)[:3]
    return [*words, needle[:6], needle[-6:]]


def _fuzzy(collapsed: str, needle: str) -> tuple[int, int] | None:
    best: tuple[float, int, int] | None = None
    seen: set[int] = set()
    for anchor in _anchors(needle):
        offset = needle.find(anchor)
        found = collapsed.find(anchor)
        while found != -1 and len(seen) < MAX_FUZZY_CANDIDATES:
            start = max(0, found - offset)
            if start not in seen:
                seen.add(start)
                window = collapsed[start:start + len(needle)]
                matcher = SequenceMatcher(None, window, needle, autojunk=False)
                if matcher.quick_ratio() >= MIN_FUZZY_RATIO:
                    ratio = matcher.ratio()
                    if ratio >= MIN_FUZZY_RATIO and (best is None or ratio > best[0]):
                        best = (ratio, start, start + len(window))
            found = collapsed.find(anchor, found + 1)
        if len(seen) >= MAX_FUZZY_CANDIDATES:
            break
    return (best[1], best[2]) if best else None


def find_span(evidence: str | None, text: str) -> tuple[int, int] | None:
    if not evidence or not isinstance(evidence, str) or not text:
        return None
    needle = evidence.strip().strip("\"'„“”")
    if len(needle) < 2:
        return None
    index = text.lower().find(needle.lower())
    if index != -1:
        return index, index + len(needle)
    if len(needle) > MAX_EVIDENCE:
        return None

    # Gleiche Wörter, anderer Leerraum oder Zeilenumbrüche
    collapsed, starts_c, starts_o = _collapsed(text)
    if not starts_c:
        return None
    compact = " ".join(needle.lower().split())
    index = collapsed.find(compact)
    if index != -1:
        return _span(index, index + len(compact), starts_c, starts_o)

    # Unscharf: kleine Abweichungen wie Satzzeichen oder ein Tippfehler
    if 8 <= len(compact) <= MAX_FUZZY_EVIDENCE:
        hit = _fuzzy(collapsed, compact)
        if hit:
            return _span(hit[0], hit[1], starts_c, starts_o)
    return None


__all__ = ["find_span"]
