"""Werte aus dem Modell prüfen und in den richtigen Typ bringen."""
from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any

from ..usecases.config import FieldDef, ListItemField


class InvalidValue(ValueError):
    pass


_EMAIL = re.compile(r"^[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}$")
_TRUE = {"true", "ja", "yes", "1", "wahr", "y", "j"}
# Platzhalter, die Modelle statt null als Text schreiben; nur als ganzer Wert, Groß-/Kleinschreibung egal
EMPTY_WORDS = frozenset({"null", "none", "n/a", "-", "–", "—", "unbekannt"})
_FALSE = {"false", "nein", "no", "0", "falsch", "n"}


# Erste Zahl im Text: Ziffern mit Tausender- und Dezimaltrennern (Punkt, Komma, Leerzeichen, Apostroph)
_NUMBER_TOKEN = re.compile(r"[-−]?\s?\d(?:[\d.,'’]|\s(?=\d{3}\b))*")
_WHOLE_EUROS = re.compile(r"[.,][-–—]{1,2}$")  # 1.234,- und 1.234,--


def _number_token(raw: str) -> str:
    match = _NUMBER_TOKEN.search(raw)
    if not match:
        raise InvalidValue("keine Zahl")
    token = re.sub(r"[\s'’]", "", match.group(0)).replace("−", "-")
    end = match.end()
    if _WHOLE_EUROS.match(raw[end - 1:end + 2]) or _WHOLE_EUROS.match(raw[end:end + 3]):
        token = token.rstrip(".,")
    return token.rstrip(".,")


def parse_number(value: Any) -> float:
    """Zahl aus dem Wert des Modells, deutsch oder englisch geschrieben.

    "10.812,13" und "10,812.13" → 10812.13; "4.800" → 4800 (Tausenderpunkt); "12,5" → 12.5;
    "1.081213" → 1.081213 (kein Tausenderpunkt, weil keine Dreiergruppe); "1.234,-" → 1234.
    Steht mehr als eine Zahl im Wert, zählt die erste. Ob der Wert zur Mail passt, prüft
    reconcile_number bzw. security/grounding.py.
    """
    if isinstance(value, bool):
        raise InvalidValue("keine Zahl")
    if isinstance(value, (int, float)):
        if value != value or value in (float("inf"), float("-inf")):
            raise InvalidValue("keine Zahl")
        return float(value)
    raw = str(value)
    if len(raw) > 200:
        raise InvalidValue("keine Zahl")
    text = _number_token(raw)
    negative = text.startswith("-")
    text = text.lstrip("-")
    if "," in text and "." in text:
        decimal = "," if text.rfind(",") > text.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        head, _, tail = text.rpartition(decimal)
        if decimal in head or not re.fullmatch(rf"\d{{1,3}}(?:{re.escape(thousands)}\d{{3}})*", head):
            raise InvalidValue("keine Zahl")
        text = head.replace(thousands, "") + "." + tail
    elif text.count(",") > 1 or text.count(".") > 1:
        sep = "," if "," in text else "."
        if not re.fullmatch(rf"\d{{1,3}}(?:{re.escape(sep)}\d{{3}})+", text):
            raise InvalidValue("keine Zahl")
        text = text.replace(sep, "")
    elif "," in text:
        text = text.replace(",", ".")  # deutsches Dezimalkomma; "12,500" ist 12,5
    elif re.fullmatch(r"\d{1,3}\.\d{3}", text):
        text = text.replace(".", "")  # deutscher Tausenderpunkt: "4.800" ist 4800
    try:
        number = float(text)
    except ValueError as exc:
        raise InvalidValue("keine Zahl") from exc
    return -number if negative else number


def number_readings(value: Any) -> list[float]:
    """Alle plausiblen Lesarten eines Zahlentexts, die übliche zuerst.

    "1.500" kann 1500 oder 1,5 heißen, "12,500" auch 12500 (englisch). Eindeutige Schreibweisen haben
    genau eine Lesart. Zahlen (int, float) werden nicht umgedeutet."""
    first = parse_number(value)
    if not isinstance(value, str):
        return [first]
    token = _number_token(value).lstrip("-")
    readings = [first]
    # Mehrdeutig ist nur ein einzelner Trenner vor genau drei Ziffern
    if token.count(",") + token.count(".") == 1 and re.fullmatch(r"\d{1,3}[.,]\d{3}", token):
        sign = -1 if first < 0 else 1
        for candidate in (token.replace(",", "").replace(".", ""), token.replace(",", ".")):
            try:
                number = sign * float(candidate)
            except ValueError:
                continue
            if number not in readings:
                readings.append(number)
    return readings


def parse_date(value: Any) -> str:
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    text = str(value).strip()
    for fmt in ("%Y-%m-%d", "%d.%m.%Y", "%d.%m.%y", "%Y/%m/%d", "%d/%m/%Y", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(text[:19] if "T" in text else text, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    raise InvalidValue("kein Datum (erwartet YYYY-MM-DD)")


def is_empty_word(value: Any) -> bool:
    """Leerer Text oder ein Platzhalter für „keine Angabe“ („null“, „None“, „n/a“, „-“, „unbekannt“)."""
    return isinstance(value, str) and (not value.strip() or value.strip().lower() in EMPTY_WORDS)


def _scalar(ftype: str, value: Any, enum_values: list[str]) -> Any:
    if value is None or is_empty_word(value):
        return None
    if ftype in ("string", "text", "phone"):
        return str(value).strip()
    if ftype == "email":
        text = str(value).strip()
        if len(text) > 254 or not _EMAIL.match(text):
            raise InvalidValue("keine gültige E-Mail-Adresse")
        return text
    if ftype == "number":
        return parse_number(value)
    if ftype == "integer":
        number = parse_number(value)
        if number != int(number):
            raise InvalidValue("keine ganze Zahl")
        return int(number)
    if ftype == "boolean":
        if isinstance(value, bool):
            return value
        text = str(value).strip().lower()
        if text in _TRUE:
            return True
        if text in _FALSE:
            return False
        raise InvalidValue("kein Ja/Nein-Wert")
    if ftype == "date":
        return parse_date(value)
    if ftype == "enum":
        text = str(value).strip()
        for option in enum_values:
            if option.lower() == text.lower():
                return option
        raise InvalidValue(f"nicht erlaubt, erlaubt sind {', '.join(enum_values)}")
    return value


def _list(items: list[ListItemField], value: Any) -> list[dict[str, Any]] | None:
    if value is None or is_empty_word(value):
        return None
    if not isinstance(value, list):
        raise InvalidValue("keine Liste")
    result = []
    for entry in value:
        if not isinstance(entry, dict):
            raise InvalidValue("Listeneintrag ist kein Objekt")
        row = {item.name: _scalar(item.type, entry.get(item.name), item.enum_values) for item in items}
        if any(v is not None for v in row.values()):
            result.append(row)
    return result


def coerce(field: FieldDef, value: Any) -> Any:
    if field.type == "list":
        return _list(field.item_fields, value)
    return _scalar(field.type, value, field.enum_values)


def is_empty(value: Any) -> bool:
    return value is None or value == "" or value == []


__all__ = ["EMPTY_WORDS", "InvalidValue", "coerce", "is_empty", "is_empty_word", "number_readings", "parse_date",
           "parse_number"]
