"""Pseudonymisieren vor dem LLM und Wiedereinsetzen danach.

Platzhalter: [TYP_n], gleicher Wert -> gleicher Platzhalter (z. B. [PERSON_1], [IBAN_1]).
Das Modell sieht nur Platzhalter; danach ersetzt reinsert() sie in den ausgelesenen Werten wieder durch
die Originale. Erkannt werden auch Varianten ohne Klammern (PERSON_1) oder mit anderen Klammern.
"""
from __future__ import annotations

import re
from typing import Any

PLACEHOLDER = re.compile(r"[\[\(<{«]?\b([A-Z][A-Z_]*?)_(\d{1,3})\b[\]\)>}»]?")


def pseudonymize(text: str, spans: list[dict], mapping: dict[str, str] | None = None) -> tuple[str, dict[str, str]]:
    mapping = {} if mapping is None else mapping
    reverse = {v: k for k, v in mapping.items()}
    counters: dict[str, int] = {}
    for key in mapping:
        kind, _, num = key.strip("[]").rpartition("_")
        counters[kind] = max(counters.get(kind, 0), int(num))
    out, pos = [], 0
    for s in sorted(spans, key=lambda s: s["start"]):
        if s["start"] < pos:
            continue
        value = text[s["start"]:s["end"]]
        key = reverse.get(value)
        if key is None:
            counters[s["type"]] = counters.get(s["type"], 0) + 1
            key = f"[{s['type']}_{counters[s['type']]}]"
            mapping[key] = value
            reverse[value] = key
        out.append(text[pos:s["start"]])
        out.append(key)
        pos = s["end"]
    out.append(text[pos:])
    return "".join(out), mapping


def reinsert(value: Any, mapping: dict[str, str]) -> Any:
    if isinstance(value, str):
        def repl(m: re.Match) -> str:
            key = f"[{m.group(1)}_{m.group(2)}]"
            return mapping.get(key, m.group(0))

        return PLACEHOLDER.sub(repl, value)
    if isinstance(value, list):
        return [reinsert(v, mapping) for v in value]
    if isinstance(value, dict):
        return {k: reinsert(v, mapping) for k, v in value.items()}
    return value
