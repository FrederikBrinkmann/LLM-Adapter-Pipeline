"""Prüft, ob ein Zitat des Modells wirklich in der Mail steht, und liefert die Stelle."""
from __future__ import annotations

import re
from difflib import SequenceMatcher

MIN_FUZZY_RATIO = 0.85


def find_span(evidence: str | None, text: str) -> tuple[int, int] | None:
    if not evidence or not text:
        return None
    needle = evidence.strip().strip("\"'„“”")
    if len(needle) < 2:
        return None
    lowered = text.lower()
    index = lowered.find(needle.lower())
    if index != -1:
        return index, index + len(needle)

    # Gleiche Wörter, anderer Leerraum oder Zeilenumbrüche
    tokens = [re.escape(t) for t in needle.split()]
    if tokens:
        match = re.search(r"\s+".join(tokens), text, flags=re.IGNORECASE)
        if match:
            return match.start(), match.end()

    # Unscharf: kleine Abweichungen wie Satzzeichen oder ein Tippfehler
    if len(needle) >= 8:
        matcher = SequenceMatcher(None, lowered, needle.lower(), autojunk=False)
        block = matcher.find_longest_match(0, len(lowered), 0, len(needle))
        if block.size:
            start = max(0, block.a - block.b)
            end = min(len(text), start + len(needle))
            ratio = SequenceMatcher(None, lowered[start:end], needle.lower(), autojunk=False).ratio()
            if ratio >= MIN_FUZZY_RATIO:
                return start, end
    return None


__all__ = ["find_span"]
