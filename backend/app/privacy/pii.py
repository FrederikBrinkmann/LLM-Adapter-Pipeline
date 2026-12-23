"""Erkennung personenbezogener Angaben nach festen Regeln (erste Fassung).

Schnittstelle: detect(text) -> list[Span]. Zusätzliche Hinweise (Namen aus dem Absender,
Muster für Kunden- oder Vertragsnummern) gehen als Schlüsselwort-Argumente hinein. Der Detektor
ist absichtlich ein eigenes Modul ohne Abhängigkeiten zur Pipeline, damit er sich messen und
später durch ein besseres Modell ersetzen lässt (siehe evaluation/).

Erkannt werden: E-Mail-Adressen, Telefonnummern, IBAN (mit Prüfziffer), BIC, USt-IdNr.,
Steuer-ID (mit Prüfziffer), Geburtsdaten (Datum nach "geb." o. ä.), Straße mit Hausnummer,
Postleitzahl mit Ort, Namen (aus dem Absender, nach Anrede und im Grußblock) und Nummern nach
Mustern aus dem Anwendungsfall.

Grenzen: Namen ohne Hinweis im Text (ohne Anrede, nicht im Absender, nicht im Grußblock) und
freie Adressangaben ohne Straßenendung werden nicht erkannt.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from ..security.validation import IBAN_LENGTHS, tax_id_ok, valid_iban


@dataclass(frozen=True)
class Span:
    start: int
    end: int
    kind: str  # PERSON EMAIL PHONE IBAN BIC VAT_ID TAX_ID DATE ADDRESS POSTCODE ID
    text: str


_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){2,7}(?: ?[A-Z0-9]{1,4})?\b")
_BIC = re.compile(r"(?i:\b(?:BIC|SWIFT)(?:[- ]?Code)?\s*[:.]?\s*)([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b")
_VAT = re.compile(r"\b(?:DE ?\d{3} ?\d{3} ?\d{3}|ATU\d{8})\b")
_TAX = re.compile(r"(?i:steuer[- ]?(?:id|identifikationsnummer)|tax[- ]?id|IdNr\.?)\s*[:.]?\s*(\d{2} ?\d{3} ?\d{3} ?\d{3})")
_PHONE = re.compile(r"(?<![\w+])(?:\+\d{1,3}[ /-]?|\b0)\d{1,5}(?:[ /-]?\d{2,8}){1,4}\b")
_BIRTH = re.compile(r"(?i:\b(?:geb(?:oren)?\.?(?: am)?|geburtsdatum|geburtstag|date of birth|born(?: on)?|dob)\s*[:.]?\s*)"
                    r"(\d{1,2}\.\s?\d{1,2}\.\s?\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\. [A-ZÄÖÜa-zäöü]+ \d{4})")
_STREET = re.compile(r"\b(?:[A-ZÄÖÜ][a-zäöüß]+(?:[- ][A-ZÄÖÜ]?[a-zäöüß]+)*)(?:straße|strasse|str\.|weg|gasse|allee|"
                     r"platz|ring|damm|ufer|chaussee| Straße| Weg| Allee| Platz| Ring)\s+\d{1,4}\s?[a-zA-Z]?\b")
_POSTCODE = re.compile(r"\b\d{5}\s+[A-ZÄÖÜ][a-zäöüß]+(?:[- ](?:an der |am |im )?[A-ZÄÖÜ][a-zäöüß]+)?\b")
_SALUTATION = re.compile(r"\b(?:Herr(?:n)?|Frau|Hr\.|Fr\.|Dr\.|Mr\.?|Mrs\.?|Ms\.?)\s+((?:Dr\.\s+)?[A-ZÄÖÜ][a-zäöüß]+"
                         r"(?:[- ][A-ZÄÖÜ][a-zäöüß]+)?)")
_CLOSING = re.compile(r"(?im)^\s*(?:mit freundlichen gr(?:ü|ue)(?:ß|ss)en|freundliche gr(?:ü|ue)(?:ß|ss)e|viele gr(?:ü|ue)(?:ß|ss)e|"
                      r"beste gr(?:ü|ue)(?:ß|ss)e|liebe gr(?:ü|ue)(?:ß|ss)e|gr(?:ü|ue)(?:ß|ss)e|mfg|lg|vg|best regards|"
                      r"kind regards|regards|sincerely|cheers)[,.!]?\s*$")
_NAME_LINE = re.compile(r"^\s*((?:Dr\.\s+)?[A-ZÄÖÜ][a-zäöüß]+(?:[- ][A-ZÄÖÜ][a-zäöüß]+){0,3})\s*$")
_NOT_NAMES = {"Ihr", "Ihre", "Team", "Kundenservice", "Support", "Service", "Geschäftsführung", "Vorstand", "Danke",
              "Vielen", "Gruß", "Grüße", "Hallo"}


def _add(spans: list[Span], start: int, end: int, kind: str, text: str) -> None:
    spans.append(Span(start, end, kind, text[start:end]))


def _signature_names(text: str) -> list[str]:
    names = []
    for match in _CLOSING.finditer(text):
        after = text[match.end():].lstrip("\n").split("\n")[:2]
        for line in after:
            hit = _NAME_LINE.match(line)
            if hit and not ({w for w in hit.group(1).split()} & _NOT_NAMES):
                names.append(hit.group(1).strip())
                break
    return names


def name_variants(names: list[str]) -> list[str]:
    """Vollständige Namen und ihre Teile (ab 3 Zeichen), längste zuerst."""
    out: set[str] = set()
    for name in names:
        clean = " ".join(str(name or "").replace('"', " ").split())
        if len(clean) < 3 or "@" in clean:
            continue
        out.add(clean)
        out.update(part for part in re.split(r"[\s,]+", clean) if len(part) >= 3 and part[0].isupper()
                   and part.rstrip(".") not in {"Dr", "Prof", "Herr", "Frau"})
    return sorted(out, key=len, reverse=True)


def detect(text: str, *, names: list[str] | None = None, id_patterns: list[re.Pattern[str]] | None = None) -> list[Span]:
    """Fundstellen ohne Überschneidung, sortiert. Bei Überschneidung gewinnt die längere."""
    text = text or ""
    spans: list[Span] = []
    for m in _EMAIL.finditer(text):
        _add(spans, m.start(), m.end(), "EMAIL", text)
    for m in _IBAN.finditer(text):
        compact = m.group(0).replace(" ", "")
        length = IBAN_LENGTHS.get(compact[:2])
        if length and len(compact) >= length and valid_iban(compact[:length]):
            _add(spans, m.start(), m.end(), "IBAN", text)
    for m in _BIC.finditer(text):
        _add(spans, m.start(1), m.end(1), "BIC", text)
    for m in _VAT.finditer(text):
        _add(spans, m.start(), m.end(), "VAT_ID", text)
    for m in _TAX.finditer(text):
        if tax_id_ok(m.group(1)):
            _add(spans, m.start(1), m.end(1), "TAX_ID", text)
    for m in _BIRTH.finditer(text):
        _add(spans, m.start(1), m.end(1), "DATE", text)
    for m in _STREET.finditer(text):
        _add(spans, m.start(), m.end(), "ADDRESS", text)
    for m in _POSTCODE.finditer(text):
        _add(spans, m.start(), m.end(), "POSTCODE", text)
    for m in _PHONE.finditer(text):
        digits = re.sub(r"\D", "", m.group(0))
        if 7 <= len(digits) <= 15:
            _add(spans, m.start(), m.end(), "PHONE", text)
    for pattern in id_patterns or []:
        for m in pattern.finditer(text):
            _add(spans, m.start(), m.end(), "ID", text)
    found_names = [m.group(1) for m in _SALUTATION.finditer(text)] + _signature_names(text)
    for name in name_variants([*(names or []), *found_names]):
        for m in re.finditer(r"(?<![\wÄÖÜäöüß])" + re.escape(name) + r"(?![\wÄÖÜäöüß])", text):
            _add(spans, m.start(), m.end(), "PERSON", text)
    # Überschneidungen: längere Fundstelle gewinnt
    spans.sort(key=lambda s: (s.start, -(s.end - s.start)))
    result: list[Span] = []
    for span in spans:
        if result and span.start < result[-1].end:
            if span.end - span.start > result[-1].end - result[-1].start:
                result[-1] = span
            continue
        result.append(span)
    return result


def patterns_from_examples(examples: list[str]) -> list[re.Pattern[str]]:
    """Aus Beispielwerten wie "VS-123456" ein Muster: Buchstaben bleiben, Ziffern werden \\d."""
    out = []
    for example in examples:
        example = (example or "").strip()
        if not 4 <= len(example) <= 40 or not re.search(r"\d", example) or " " in example:
            continue
        parts = []
        for chunk in re.findall(r"\d+|[A-Za-z]+|[^A-Za-z\d]", example):
            if chunk.isdigit():
                parts.append(rf"\d{{{len(chunk)}}}")
            elif chunk.isalpha():
                parts.append(re.escape(chunk))
            else:
                parts.append(re.escape(chunk))
        out.append(re.compile(r"\b" + "".join(parts) + r"\b"))
    return out


__all__ = ["Span", "detect", "name_variants", "patterns_from_examples"]
