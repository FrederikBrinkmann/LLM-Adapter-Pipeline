"""Pseudonymisierung vor externen Sprachmodellen: Angaben durch feste Platzhalter ersetzen und danach
wieder einsetzen.

Die Zuordnung (Platzhalter -> Original) lebt nur im Speicher, für eine Anfrage, und wird nie
geloggt oder gespeichert. Gleiche Werte bekommen denselben Platzhalter ([PERSON_1], [IBAN_1] ...).

Wann: LLM_PIPELINE_PSEUDONYMIZE_MODELS
- external (Standard): alle Modelle außer lokalen (data_location "local")
- third_country: nur Modelle mit Verarbeitung außerhalb der EU/des EWR
- all: auch lokale Modelle; off: nie
"""
from __future__ import annotations

import re
from typing import Any

from ..config import settings
from .pii import Span, detect

_PLACEHOLDER = re.compile(r"\[(?:PERSON|EMAIL|PHONE|IBAN|BIC|VAT_ID|TAX_ID|DATE|ADDRESS|POSTCODE|ID)_\d{1,4}\]")


def should_pseudonymize(data_location: str | None, mode: str | None = None) -> bool:
    mode = mode or settings.pseudonymize_models
    if mode == "off":
        return False
    if mode == "all":
        return True
    if mode == "third_country":
        return data_location in ("us", "cn")
    return data_location != "local"  # external: auch "nicht angegeben" gilt als extern


class Pseudonymizer:
    def __init__(self, names: list[str] | None = None, id_patterns: list[re.Pattern[str]] | None = None) -> None:
        self.names = names or []
        self.id_patterns = id_patterns or []
        self._forward: dict[str, str] = {}
        self._reverse: dict[str, str] = {}
        self._counts: dict[str, int] = {}

    def __repr__(self) -> str:  # nie die Zuordnung zeigen
        return f"Pseudonymizer({len(self._forward)} Werte)"

    @property
    def replaced(self) -> int:
        return len(self._forward)

    def _placeholder(self, span: Span) -> str:
        key = span.text.strip()
        if key not in self._forward:
            self._counts[span.kind] = self._counts.get(span.kind, 0) + 1
            token = f"[{span.kind}_{self._counts[span.kind]}]"
            self._forward[key] = token
            self._reverse[token] = key
        return self._forward[key]

    def mask(self, text: str) -> str:
        if not text:
            return text
        # Platzhalter, die schon im Text stehen, würden beim Zurückschreiben echte Werte einsetzen
        text = _PLACEHOLDER.sub(lambda m: m.group(0).replace("[", "(").replace("]", ")"), text)
        spans = detect(text, names=self.names, id_patterns=self.id_patterns)
        # Bekannte Werte auch dort ersetzen, wo der Detektor sie in diesem Text nicht sieht
        out, pos = [], 0
        for span in spans:
            out.append(text[pos:span.start])
            out.append(self._placeholder(span))
            pos = span.end
        out.append(text[pos:])
        masked = "".join(out)
        for original, token in sorted(self._forward.items(), key=lambda kv: len(kv[0]), reverse=True):
            if len(original) >= 4 and original in masked:
                masked = masked.replace(original, token)
        return masked

    def unmask(self, value: Any) -> Any:
        if isinstance(value, str):
            return _PLACEHOLDER.sub(lambda m: self._reverse.get(m.group(0), m.group(0)), value)
        if isinstance(value, list):
            return [self.unmask(v) for v in value]
        if isinstance(value, dict):
            return {k: self.unmask(v) for k, v in value.items()}
        return value


__all__ = ["Pseudonymizer", "should_pseudonymize"]
