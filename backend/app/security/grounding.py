"""Belegprüfung: Steht ein ausgelesener Wert wirklich in der Mail?

Für IBAN, Betrag, Datum, E-Mail-Adresse, Telefonnummer und Referenznummern wird geprüft, ob der
Wert (nach Normalisierung: Leerzeichen und Punkte in IBANs, Dezimalkomma, Datumsformate) im
bereinigten Text der Mail vorkommt. Fehlt er, bekommt das Feld den Hinweis not_in_source
("nicht in der Mail gefunden") und der Vorgang geht in die Prüfung. Das fängt erfundene Werte
und manche durch Manipulation eingeschleuste Werte ab, ohne ein zweites Modell.

Relative Datumsangaben ("gestern", "nächsten Montag") lassen sich nicht im Text wiederfinden;
enthält die Mail solche Wörter, bleibt das Datum ungeprüft.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

from .validation import _amount_role, _kind, compact

MAX_SOURCE = 200_000
MONTHS = {
    "januar": 1, "jan": 1, "january": 1, "februar": 2, "feb": 2, "february": 2, "märz": 3, "maerz": 3, "mär": 3,
    "march": 3, "mar": 3, "april": 4, "apr": 4, "mai": 5, "may": 5, "juni": 6, "jun": 6, "june": 6, "juli": 7,
    "jul": 7, "july": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9, "oktober": 10, "okt": 10,
    "october": 10, "oct": 10, "november": 11, "nov": 11, "dezember": 12, "dez": 12, "december": 12, "dec": 12,
}
_MONTH_WORD = "|".join(sorted(MONTHS, key=len, reverse=True))
_DATE_NUMERIC = re.compile(r"\b(\d{1,2})\s?[./]\s?(\d{1,2})(?:\s?[./]\s?(\d{2,4}))?\b")
_DATE_ISO = re.compile(r"\b(\d{4})-(\d{1,2})-(\d{1,2})\b")
_DATE_WORD = re.compile(rf"\b(\d{{1,2}})\.?\s{{0,3}}({_MONTH_WORD})\.?(?:\s{{0,3}}(\d{{4}}))?\b", re.I)
_DATE_WORD_EN = re.compile(rf"\b({_MONTH_WORD})\.?\s{{0,3}}(\d{{1,2}})(?:st|nd|rd|th)?,?(?:\s{{0,3}}(\d{{4}}))?\b", re.I)
_RELATIVE = re.compile(r"\b(?:heute|gestern|vorgestern|morgen|übermorgen|uebermorgen|letzte[nmr]?\s+woche|"
                       r"nächste[nmr]?|naechste[nmr]?|kommende[nmr]?|montag|dienstag|mittwoch|donnerstag|freitag|"
                       r"samstag|sonntag|today|yesterday|tomorrow|last\s+week|next\s+week)\b", re.I)
_NUMBER = re.compile(r"(?<![\d.,])\d{1,3}(?:[.,\s']\d{3})+(?:[.,]\d{1,2})?(?![\d])|(?<![\d.,])\d+(?:[.,]\d{1,2})?(?![\d])")
_PHONE = re.compile(r"\+?\d[\d\s()/.\-]{4,30}\d")
_REFERENCE = re.compile(r"(?:nummer|number|_nr$|^nr_|_nr_|^nr$|referenz|reference|aktenzeichen|kennzeichen|vertrag|"
                        r"police|policy|bestell|order|ticket|vorgang|kundennr|rechnungsnr|invoice)", re.I)
_AMOUNT_NAME = re.compile(r"betrag|amount|summe|preis|price|kosten|cost|eur|gebühr|gebuehr|schaden", re.I)


class Source:
    """Text der Mail in den Formen, in denen Werte gesucht werden (einmal je Vorgang berechnet)."""

    def __init__(self, text: str) -> None:
        self.text = (text or "")[:MAX_SOURCE]
        self.lower = self.text.lower()
        self.compact = compact(re.sub(r"[./]", "", self.text))
        self.alnum = re.sub(r"[^0-9a-z]", "", self.lower)
        self.relative_dates = bool(_RELATIVE.search(self.text))
        self._numbers: set[float] | None = None
        self._tokens: list[tuple[str, float]] | None = None
        self._dates: list[tuple[int, int, int | None]] | None = None
        self._phones: list[str] | None = None

    def numbers(self) -> set[float]:
        if self._numbers is None:
            from ..pipeline.values import InvalidValue, parse_number

            found: set[float] = set()
            for match in _NUMBER.finditer(self.text):
                raw = match.group(0).replace(" ", "").replace("'", "")
                try:
                    found.add(round(parse_number(raw), 2))
                except InvalidValue:
                    continue
                # 1.500 kann 1500 oder 1,5 heißen, 1,500 auch 1500 (englisch)
                for alternative in (raw, raw.replace(",", "")) if raw.count(",") + raw.count(".") == 1 else ():
                    try:
                        found.add(round(float(alternative), 2))
                    except ValueError:
                        pass
            self._numbers = found
        return self._numbers

    def number_tokens(self) -> list[tuple[str, float]]:
        """(nur Ziffern, Wert) je Zahl im Text, z. B. ("1081213", 10812.13) für "10.812,13"."""
        if self._tokens is None:
            from ..pipeline.values import InvalidValue, parse_number

            tokens = []
            for match in _NUMBER.finditer(self.text):
                raw = match.group(0).replace(" ", "").replace("'", "")
                try:
                    tokens.append((re.sub(r"\D", "", raw), round(parse_number(raw), 2)))
                except InvalidValue:
                    continue
            self._tokens = tokens
        return self._tokens

    def has_number(self, number: float) -> bool:
        return any(abs(number - n) < 0.005 for n in self.numbers())

    def dates(self) -> list[tuple[int, int, int | None]]:
        """(Tag, Monat, Jahr oder None) aller Datumsangaben im Text."""
        if self._dates is None:
            out: list[tuple[int, int, int | None]] = []
            for d, m, y in _DATE_NUMERIC.findall(self.text):
                out.append((int(d), int(m), _year(y)))
                out.append((int(m), int(d), _year(y)))  # 12/14/2026 (US-Schreibweise)
            out += [(int(d), int(m), int(y)) for y, m, d in _DATE_ISO.findall(self.text)]
            out += [(int(d), MONTHS[m.lower()], _year(y)) for d, m, y in _DATE_WORD.findall(self.text)]
            out += [(int(d), MONTHS[m.lower()], _year(y)) for m, d, y in _DATE_WORD_EN.findall(self.text)]
            self._dates = out
        return self._dates

    def phones(self) -> list[str]:
        if self._phones is None:
            self._phones = [re.sub(r"\D", "", m.group(0)) for m in _PHONE.finditer(self.text)]
        return self._phones


def _year(text: str) -> int | None:
    if not text:
        return None
    year = int(text)
    return year + 2000 if year < 100 else year


def kind(name: str, ftype: str) -> str | None:
    """Welche Belegprüfung zu einem Feld gehört; None: keine."""
    found = _kind(name, ftype)
    if found in ("iban", "email", "phone", "date"):
        return found
    if _amount_role(name) or (ftype in ("number", "integer") and _AMOUNT_NAME.search(name)):
        return "amount"
    if ftype in ("string", "text", "integer") and _REFERENCE.search(name):
        return "reference"
    return None


def grounded(name: str, ftype: str, value: Any, source: Source) -> bool:
    """True, wenn der Wert im Text steht oder für dieses Feld keine Prüfung vorgesehen ist."""
    if value is None or value == "" or isinstance(value, (list, dict, bool)) or not source.text.strip():
        return True
    what = kind(name, ftype)
    text = str(value).strip()
    if what is None or not text:
        return True
    if what == "iban":
        return compact(re.sub(r"[./]", "", text)) in source.compact
    if what == "email":
        return text.lower() in source.lower
    if what == "phone":
        digits = re.sub(r"\D", "", text)
        if len(digits) < 6:
            return True
        tail = digits[-8:]
        return any(p.endswith(tail) for p in source.phones())
    if what == "amount":
        from ..pipeline.values import InvalidValue, parse_number

        try:
            number = round(parse_number(value), 2)
        except InvalidValue:
            return True  # Format prüft validation.py
        return any(abs(number - n) < 0.005 for n in source.numbers())
    if what == "date":
        if source.relative_dates:
            return True
        try:
            parsed = date.fromisoformat(text[:10])
        except ValueError:
            return True  # Format prüft validation.py
        return any(d == parsed.day and m == parsed.month and (y is None or y == parsed.year)
                   for d, m, y in source.dates())
    # Referenznummern: nur Buchstaben und Ziffern vergleichen
    needle = re.sub(r"[^0-9a-z]", "", text.lower())
    return len(needle) < 3 or needle in source.alnum


def reconcile_number(raw: Any, parsed: float, sources: list[Source]) -> float:
    """Lesart einer Zahl, die in der Belegstelle bzw. der Mail steht.

    1. Steht der gelesene Wert in der Quelle, bleibt er.
    2. Sonst die andere Lesart eines mehrdeutigen Texts ("1.500": 1500 oder 1,5), wenn genau sie dort steht.
    3. Sonst, wenn das Modell die Trenner verloren hat (1081213 oder "1.081213" für "10.812,13"): die Zahl
       der Quelle mit genau diesen Ziffern, wenn es genau eine gibt.
    Passt nichts, bleibt der Wert; die Belegprüfung (check) meldet ihn dann bei Beträgen als not_in_source.
    """
    from ..pipeline.values import InvalidValue, number_readings

    sources = [s for s in sources if s.text.strip()]
    if not sources or any(s.has_number(parsed) for s in sources):
        return parsed
    try:
        readings = number_readings(raw)
    except InvalidValue:
        return parsed
    for source in sources:
        for reading in readings[1:]:
            if source.has_number(reading):
                return reading
    digits = re.sub(r"\D", "", str(raw).split("e")[0])
    if len(digits) >= 4:
        for source in sources:
            found = {value for d, value in source.number_tokens() if d == digits}
            if len(found) == 1:
                return found.pop() * (-1 if parsed < 0 else 1)
    return parsed


def check(fields: dict[str, Any], types: dict[str, str], text: str) -> dict[str, list[str]]:
    """Felder, deren Wert nicht in der Mail steht: {Name: ["not_in_source"]}."""
    source = Source(text)
    return {name: ["not_in_source"] for name, value in fields.items()
            if not grounded(name, types.get(name, "string"), value, source)}


__all__ = ["Source", "check", "grounded", "kind", "reconcile_number"]
