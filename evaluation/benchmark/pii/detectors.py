"""PII-Erkenner als Baselines: (a) Regeln mit Prüfsummen, (b) deutsches NER-Modell (spaCy), (c) Kombination.

Alle Erkenner liefern Spans {"type", "start", "end", "value"} in der Taxonomie aus schema.PII_TYPES.
Für Pseudonymisierung zählt Recall mehr als Präzision: im Zweifel wird maskiert.
"""
from __future__ import annotations

import re
from functools import lru_cache
from typing import Callable

from ..normalize import iban_valid

Span = dict


def _span(kind: str, start: int, end: int, text: str) -> Span:
    return {"type": kind, "start": start, "end": end, "value": text[start:end]}


def luhn_ok(digits: str) -> bool:
    nums = [int(d) for d in digits][::-1]
    total = sum(n if i % 2 == 0 else (n * 2 - 9 if n * 2 > 9 else n * 2) for i, n in enumerate(nums))
    return len(nums) >= 13 and total % 10 == 0


# Reihenfolge = Vorrang bei Überlappung
_IBAN = re.compile(r"\b[A-Za-z]{2}\d{2}(?:[ \-]{0,2}[A-Za-z0-9]{4}){2,7}(?:[ \-]{0,2}[A-Za-z0-9]{1,4})?\b")
_EMAIL = re.compile(r"(?<![\w.+-])[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}")
_URL = re.compile(r"\bhttps?://[^\s<>\"]{3,200}")
_IPV4 = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")
_VAT = re.compile(r"\b(?:DE|ATU|CHE)[ ]?\d{3}[ .]?\d{3}[ .]?\d{3}\b")
_STNR = re.compile(r"\b\d{2,3}/\d{3}/\d{4,5}\b")
_STEUER_ID = re.compile(r"(?i:steuer-?id(?:entifikationsnummer)?|idnr\.?|tax id)\s*[:.]?\s*(\d{2}\s?\d{3}\s?\d{3}\s?\d{3})")
_CARD = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")
_BIC_CTX = re.compile(r"(?i:\bbic|swift)\W{0,5}([A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?)\b")
_BIC_BARE = re.compile(r"\b[A-Z]{4}(?:DE|AT|CH|NL|BE|FR|IT|ES|LU|GB|PL)[A-Z0-9]{2}(?:[A-Z0-9]{3})?\b")
_DATE = r"(?:\d{1,2}\.\s?\d{1,2}\.\s?\d{2,4}|\d{4}-\d{2}-\d{2}|\d{1,2}\.\s?(?:Jan|Feb|Mär|Apr|Mai|Jun|Jul|Aug|Sep|Okt|Nov|Dez)[a-zä]*\.?\s\d{4}|\d{1,2}/\d{1,2}/\d{4})"
_BIRTH = re.compile(r"(?i:geb\.|geboren(?:\s+am)?|geburtsdatum|date of birth|dob|born(?:\s+on)?)\W{0,12}(" + _DATE + ")")
_PLATE = re.compile(r"\b[A-ZÄÖÜ]{1,3}-[A-Z]{1,2}\s?\d{1,4}[EH]?\b")
_KENN_CTX = re.compile(
    r"(?i:(?:kunden|vertrags|versicherungs(?:schein)?|policen|mitglieds|personal|ausweis|pass|führerschein|"
    r"sozialversicherungs|versicherten|konto|abo|bestell|auftrags)[- ]?(?:nummer|nr\.?|no\.?)|police|vertrag|"
    r"customer (?:no|number)|contract|policy|ref\.?)\s*[:#]?\s*([A-Z0-9][A-Z0-9/\-]{3,24}\d)")
_KENN_FMT = re.compile(r"\b(?:VS-\d{6}|K-\d{5}|B-\d{4}-\d{5}|KD[/-]?\d{5,8}(?:-[A-Z]{1,3})?|V-\d{7})\b")
_PHONE = re.compile(r"(?<![\w/.,])(?:(?:\+|00)\d{2}[ ]?(?:\(0\))?[ ]?\(?\d{1,5}\)?|\(?0\d{1,5}\)?)[ /\-]?\d[\d \-]{3,14}\d(?![\d.,])")
_STREET = re.compile(
    r"\b(?:[A-ZÄÖÜ][a-zäöüß]+[- ])*[A-ZÄÖÜ][\wäöüß.-]*?(?:straße|strasse|str\.|weg|allee|platz|gasse|ring|damm|ufer|"
    r"chaussee|steig|pfad|markt|garten|hof|berg|stieg|kamp|twiete)\s+\d{1,4}[a-z]?(?:\s?[-/]\s?\d{1,4}[a-z]?)?\b")
_STREET_PREFIX = re.compile(r"\b(?:Am|An der|An den|Im|In der|Auf der|Zum|Zur)\s+[A-ZÄÖÜ][\wäöüß-]+\s+\d{1,4}[a-z]?\b")
_PLZ_CITY = re.compile(r"\b\d{5}\s+[A-ZÄÖÜ][\wäöüß.-]+(?:\s(?:an der|am|im|in der|bei|ob der)\s[A-ZÄÖÜ][\wäöüß-]+)?(?:\s\([\wäöüß. ]+\))?")
_SALUTATION = re.compile(r"\b(?:Herrn?|Frau|Hr\.|Fr\.|Dr\.|Mr\.?|Mrs\.?|Ms\.?)\s+((?:Dr\.[ ])?[A-ZÄÖÜ][\wäöüß'-]+(?:[ ][A-ZÄÖÜ][\wäöüß'-]+){0,2})")
_SIGN_NAME = re.compile(r"(?mi:^(?:mit freundlichen grüßen|viele grüße|beste grüße|freundliche grüße|liebe grüße|"
                        r"gruß|vg|mfg|best regards,?|kind regards,?|regards,?|thanks,?)\s*\n(?:<[^>]{0,20}>)?\s*"
                        r"((?:Dr\.[ ])?[A-ZÄÖÜ][\wäöüß'-]+(?:[ ][A-ZÄÖÜ][\wäöüß'-]+){1,2}))")
_FROM_NAME = re.compile(r"(?m:^(?:Von|From|An|To|Absender|Kontoinhaber|Inhaber|Beneficiary|Account holder|Name)\s*:\s*"
                        r"((?:Dr\.[ ])?[A-ZÄÖÜ][\wäöüß'-]+(?:[ ][A-ZÄÖÜ][\wäöüß'-]+){1,2}))")


def regex_detect(text: str) -> list[Span]:
    found: list[Span] = []

    def add(kind: str, start: int, end: int) -> None:
        found.append(_span(kind, start, end, text))

    for m in _IBAN.finditer(text):
        raw = m.group(0)
        compact = re.sub(r"[ \-]", "", raw).upper()
        if iban_valid(compact) or re.fullmatch(r"DE\d{20}", compact):
            add("IBAN", m.start(), m.end())
    for m in _EMAIL.finditer(text):
        add("EMAIL", m.start(), m.end())
    for m in _IPV4.finditer(text):
        if all(int(p) <= 255 for p in m.group(0).split(".")):
            add("ONLINE_ID", m.start(), m.end())
    for m in _VAT.finditer(text):
        add("STEUER_ID", m.start(), m.end())  # auch bei falscher Prüfziffer maskieren (Recall vor Präzision)
    for m in _STNR.finditer(text):
        add("STEUER_ID", m.start(), m.end())
    for m in _STEUER_ID.finditer(text):
        add("STEUER_ID", m.start(1), m.end(1))
    for m in _CARD.finditer(text):
        if luhn_ok(re.sub(r"\D", "", m.group(0))):
            add("KONTONUMMER", m.start(), m.end())
    for m in _BIC_CTX.finditer(text):
        add("BIC", m.start(1), m.end(1))
    for m in _BIC_BARE.finditer(text):
        if re.search(r"\d", m.group(0)[6:]) or len(m.group(0)) == 11:
            add("BIC", m.start(), m.end())
    for m in _BIRTH.finditer(text):
        add("GEBURTSDATUM", m.start(1), m.end(1))
    for m in _PLATE.finditer(text):
        add("KFZ_KENNZEICHEN", m.start(), m.end())
    for m in _KENN_FMT.finditer(text):
        add("KENNNUMMER", m.start(), m.end())
    for m in _KENN_CTX.finditer(text):
        add("KENNNUMMER", m.start(1), m.end(1))
    for m in _PHONE.finditer(text):
        if len(re.sub(r"\D", "", m.group(0))) >= 7:
            add("TELEFON", m.start(), m.end())
    for pattern in (_STREET, _STREET_PREFIX, _PLZ_CITY):
        for m in pattern.finditer(text):
            add("ADRESSE", m.start(), m.end() - (1 if m.group(0).endswith(".") else 0))
    for pattern in (_SALUTATION, _SIGN_NAME, _FROM_NAME):
        for m in pattern.finditer(text):
            add("PERSON", m.start(1), m.end(1))
    return resolve(found, text)


def resolve(spans: list[Span], text: str) -> list[Span]:
    """Überlappungen auflösen: frühere Regel (Liste) bzw. längerer Span gewinnt; ADRESSE/PERSON-Nachbarn verbinden."""
    from ..sources.convert import clean_spans

    priority = {t: i for i, t in enumerate(["IBAN", "EMAIL", "ONLINE_ID", "STEUER_ID", "KONTONUMMER", "BIC",
                                            "GEBURTSDATUM", "KFZ_KENNZEICHEN", "KENNNUMMER", "TELEFON", "ADRESSE",
                                            "PERSON", "ORGANISATION"])}
    chosen: list[Span] = []
    for s in sorted(spans, key=lambda s: (priority.get(s["type"], 99), -(s["end"] - s["start"]), s["start"])):
        if any(s["start"] < c["end"] and c["start"] < s["end"] for c in chosen):
            continue
        chosen.append(s)
    return clean_spans(text, chosen)


# --- NER (spaCy) ------------------------------------------------------------------------------------
SPACY_MODEL = "de_core_news_md"
SPACY_MAP = {"PER": "PERSON", "LOC": "ADRESSE", "ORG": "ORGANISATION"}


@lru_cache(maxsize=1)
def _nlp():
    import spacy

    return spacy.load(SPACY_MODEL, disable=["parser", "lemmatizer", "tagger", "morphologizer", "attribute_ruler"])


def ner_detect(text: str) -> list[Span]:
    doc = _nlp()(text[:100_000])
    spans = [_span(SPACY_MAP[e.label_], e.start_char, e.end_char, text) for e in doc.ents if e.label_ in SPACY_MAP]
    return resolve(spans, text)


def combo_detect(text: str) -> list[Span]:
    """Regeln zuerst (strukturierte Typen), NER ergänzt Namen, Orte, Firmen."""
    return resolve(regex_detect(text) + ner_detect(text), text)


DETECTORS: dict[str, Callable[[str], list[Span]]] = {"regex": regex_detect, "ner": ner_detect, "combo": combo_detect}
