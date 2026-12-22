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
_FALSE = {"false", "nein", "no", "0", "falsch", "n"}


def parse_number(value: Any) -> float:
    if isinstance(value, bool):
        raise InvalidValue("keine Zahl")
    if isinstance(value, (int, float)):
        return float(value)
    raw = str(value)
    if len(raw) > 200:
        raise InvalidValue("keine Zahl")
    text = re.sub(r"[^\d,.\-]", "", raw)
    if not re.search(r"\d", text):
        raise InvalidValue("keine Zahl")
    if "," in text and "." in text:
        decimal = "," if text.rfind(",") > text.rfind(".") else "."
        thousands = "." if decimal == "," else ","
        text = text.replace(thousands, "").replace(decimal, ".")
    elif "," in text:
        text = text.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"-?\d{1,3}(\.\d{3})+", text):
        text = text.replace(".", "")
    try:
        return float(text)
    except ValueError as exc:
        raise InvalidValue("keine Zahl") from exc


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


def _scalar(ftype: str, value: Any, enum_values: list[str]) -> Any:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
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
    if value is None:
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


__all__ = ["InvalidValue", "coerce", "is_empty", "parse_date", "parse_number"]
