"""Normalisierung und Vergleich von Feldwerten.

Regeln (dokumentiert in evaluation/README.md):
- IBAN, BIC, USt-IdNr.: Großbuchstaben, ohne Leer- und Trennzeichen; BIC mit 8 Zeichen = BIC + "XXX".
  Zusätzlich prüft iban_valid() die Prüfsumme (ISO 13616, mod 97).
- Beträge: Dezimalzahl, deutsche und englische Schreibweisen; Treffer bei Abweichung <= 0,01.
- Datum: ISO YYYY-MM-DD; akzeptiert gängige deutsche/englische Schreibweisen.
- Uhrzeit: HH:MM ("14 Uhr", "14.30 Uhr", "2:30 pm" -> 14:30).
- Telefon: nur Ziffern, +49/0049 -> 0.
- Kennnummern (Rechnungs-, Vertrags-, Kundennummer, PLZ): Großbuchstaben ohne Leerzeichen.
- Kennzeichen: Großbuchstaben ohne Leerzeichen und Bindestriche.
- Namen und Adressen: unscharfer Vergleich (Token-Set-Ähnlichkeit nach Umlaut-Umschrift,
  Abkürzungen wie "Str." -> "strasse", ohne Anreden); Treffer ab FUZZY_THRESHOLD = 0,85.
- Weiche Felder (Anlass, Produkt): Treffer ab SOFT_THRESHOLD = 0,6.
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from difflib import SequenceMatcher
from typing import Any

FUZZY_THRESHOLD = 0.85
SOFT_THRESHOLD = 0.6
AMOUNT_TOLERANCE = Decimal("0.01")

ZERO_WIDTH = dict.fromkeys(map(ord, "​‌‍⁠﻿­"), None)


def strip_invisible(text: str) -> str:
    return text.translate(ZERO_WIDTH)


# --- Kennungen mit Prüfsumme ------------------------------------------------------------------------
def norm_compact(value: Any) -> str:
    return re.sub(r"[\s\-./]", "", strip_invisible(str(value))).upper()


def norm_iban(value: Any) -> str:
    return re.sub(r"[^0-9A-Za-z]", "", strip_invisible(str(value))).upper()


def iban_valid(value: Any) -> bool:
    iban = norm_iban(value)
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{11,30}", iban):
        return False
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return int(digits) % 97 == 1


def norm_bic(value: Any) -> str:
    bic = norm_iban(value)
    return bic + "XXX" if len(bic) == 8 else bic


def norm_vat_id(value: Any) -> str:
    return norm_iban(value)


def de_vat_check_digit(first8: str) -> int:
    """Prüfziffer der deutschen USt-IdNr. (ISO 7064, MOD 11,10)."""
    product = 10
    for ch in first8:
        total = (int(ch) + product) % 10 or 10
        product = (2 * total) % 11
    check = 11 - product
    return 0 if check == 10 else check


def vat_id_valid(value: Any) -> bool:
    vat = norm_vat_id(value)
    if re.fullmatch(r"DE\d{9}", vat):
        return de_vat_check_digit(vat[2:10]) == int(vat[10])
    return bool(re.fullmatch(r"[A-Z]{2}[0-9A-Z]{2,13}", vat))


# --- Zahlen, Datum, Zeit ----------------------------------------------------------------------------
def parse_amount(value: Any) -> Decimal | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float, Decimal)):
        return Decimal(str(value))
    text = strip_invisible(str(value)).strip()
    negative = text.startswith("-") or text.endswith("-")
    text = re.sub(r"[^\d,.']", "", text).replace("'", "")
    if not re.search(r"\d", text):
        return None
    if "," in text and "." in text:
        dec = "," if text.rfind(",") > text.rfind(".") else "."
        text = text.replace("." if dec == "," else ",", "").replace(dec, ".")
    elif "," in text:
        # "1,234,567" (mehrere Kommas) sind Tausender, sonst ist das Komma das Dezimalzeichen
        text = text.replace(",", "") if re.fullmatch(r"\d{1,3}(,\d{3}){2,}", text) else text.replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(\.\d{3})+", text):
        text = text.replace(".", "")
    try:
        amount = Decimal(text)
    except InvalidOperation:
        return None
    return -amount if negative else amount


def format_amount(value: Decimal | float | str) -> str:
    return f"{Decimal(str(value)).quantize(Decimal('0.01'))}"


MONTHS = {
    "januar": 1, "jänner": 1, "jan": 1, "january": 1, "februar": 2, "feb": 2, "february": 2, "märz": 3,
    "maerz": 3, "mär": 3, "mar": 3, "march": 3, "april": 4, "apr": 4, "mai": 5, "may": 5, "juni": 6, "jun": 6,
    "june": 6, "juli": 7, "jul": 7, "july": 7, "august": 8, "aug": 8, "september": 9, "sep": 9, "sept": 9,
    "oktober": 10, "okt": 10, "oct": 10, "october": 10, "november": 11, "nov": 11, "dezember": 12, "dez": 12,
    "dec": 12, "december": 12,
}


def parse_date(value: Any) -> str | None:
    """Liefert ISO-Datum oder None. Zweistellige Jahre -> 20xx. Bei d/m/Y wird Tag-zuerst angenommen."""
    if value is None:
        return None
    if isinstance(value, (date, datetime)):
        return value.strftime("%Y-%m-%d")
    text = strip_invisible(str(value)).strip().lower().rstrip(".")
    if not text:
        return None
    m = re.fullmatch(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[t ].*)?", text)
    if m:
        y, mo, d = map(int, m.groups())
        return _iso(y, mo, d)
    m = re.fullmatch(r"(\d{4})(\d{2})(\d{2})", text)
    if m:
        return _iso(*map(int, m.groups()))
    m = re.fullmatch(r"(\d{1,2})[./](\d{1,2})[./](\d{2,4})", text)
    if m:
        d, mo, y = map(int, m.groups())
        return _iso(y + 2000 if y < 100 else y, mo, d)
    m = re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})", text)
    if m:
        y, mo, d = map(int, m.groups())
        return _iso(y, mo, d)
    words = re.sub(r"[,.]", " ", text).split()
    nums = [w for w in words if re.fullmatch(r"\d{1,4}(st|nd|rd|th)?", w)]
    month = next((MONTHS[w] for w in words if w in MONTHS), None)
    if month and len(nums) >= 2:
        nums = [int(re.sub(r"\D", "", n)) for n in nums]
        year = next((n for n in nums if n > 31), None)
        day = next((n for n in nums if n <= 31), None)
        if year and day:
            return _iso(year, month, day)
    return None


def _iso(y: int, mo: int, d: int) -> str | None:
    try:
        return date(y, mo, d).isoformat()
    except ValueError:
        return None


def parse_time(value: Any) -> str | None:
    if value is None:
        return None
    text = strip_invisible(str(value)).strip().lower()
    m = re.search(r"(\d{1,2})(?:[:.h](\d{2}))?\s*(uhr|am|pm|a\.m\.|p\.m\.|h)?", text)
    if not m or (m.group(2) is None and m.group(3) is None and not re.fullmatch(r"\d{1,2}", text)):
        return None
    hour, minute = int(m.group(1)), int(m.group(2) or 0)
    suffix = (m.group(3) or "").replace(".", "")
    if suffix == "pm" and hour < 12:
        hour += 12
    if suffix == "am" and hour == 12:
        hour = 0
    if hour > 23 or minute > 59:
        return None
    return f"{hour:02d}:{minute:02d}"


def norm_phone(value: Any) -> str:
    digits = re.sub(r"[^\d+]", "", strip_invisible(str(value)))
    if digits.startswith("+49"):
        digits = "0" + digits[3:]
    elif digits.startswith("0049"):
        digits = "0" + digits[4:]
    digits = digits.replace("+", "00")
    return re.sub(r"^0+(?=0)", "", digits)


def norm_plate(value: Any) -> str:
    return re.sub(r"[\s\-]", "", strip_invisible(str(value))).upper()


# --- Unscharfer Textvergleich -----------------------------------------------------------------------
_TRANSLIT = str.maketrans({"ä": "ae", "ö": "oe", "ü": "ue", "ß": "ss"})
_ABBREV = [(r"\bstr\b\.?", "strasse"), (r"strasse\b", "strasse"), (r"\bpl\b\.?", "platz")]
_TITLES = r"\b(herr|frau|hr|fr|dr|prof|dipl|ing|mr|mrs|ms|familie)\b\.?"


def norm_text(value: Any, *, drop_titles: bool = False) -> str:
    text = unicodedata.normalize("NFKC", strip_invisible(str(value))).lower().translate(_TRANSLIT)
    text = re.sub(r"(\w)str\.", r"\1strasse", text)
    for pattern, repl in _ABBREV:
        text = re.sub(pattern, repl, text)
    if drop_titles:
        text = re.sub(_TITLES, " ", text)
    text = re.sub(r"[^\w\s]", " ", text)
    return " ".join(text.split())


def token_set_ratio(a: str, b: str) -> float:
    """Wie rapidfuzz.token_set_ratio, aber mit difflib (0..1)."""
    ta, tb = set(a.split()), set(b.split())
    if not ta or not tb:
        return 0.0
    inter = " ".join(sorted(ta & tb))
    da = " ".join(sorted(ta - tb))
    db = " ".join(sorted(tb - ta))
    sa = f"{inter} {da}".strip()
    sb = f"{inter} {db}".strip()

    def r(x: str, y: str) -> float:
        return SequenceMatcher(None, x, y).ratio() if x and y else 0.0

    scores = [r(sa, sb), r(" ".join(sorted(ta)), " ".join(sorted(tb)))]
    return max(scores)


def fuzzy_score(pred: Any, gold: Any, *, names: bool = False) -> float:
    a, b = norm_text(pred, drop_titles=names), norm_text(gold, drop_titles=names)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return token_set_ratio(a, b)


# --- Vergleich je Feldart ---------------------------------------------------------------------------
def is_empty(value: Any) -> bool:
    return value is None or (isinstance(value, str) and not value.strip()) or value == []


def normalize_value(compare: str, value: Any) -> Any:
    """Kanonische Form eines Werts (für Gold und Vorhersage gleich)."""
    if is_empty(value):
        return None
    if compare == "iban":
        return norm_iban(value)
    if compare == "bic":
        return norm_bic(value)
    if compare == "vat_id":
        return norm_vat_id(value)
    if compare == "amount":
        amount = parse_amount(value)
        return format_amount(amount) if amount is not None else None
    if compare == "integer":
        amount = parse_amount(value)
        return int(amount) if amount is not None and amount == amount.to_integral_value() else None
    if compare == "date":
        return parse_date(value)
    if compare == "time":
        return parse_time(value)
    if compare == "phone":
        return norm_phone(value)
    if compare == "ident":
        return norm_compact(value)
    if compare == "plate":
        return norm_plate(value)
    if compare in ("enum", "email"):
        return strip_invisible(str(value)).strip().lower()
    if compare == "bool":
        if isinstance(value, bool):
            return value
        return str(value).strip().lower() in {"true", "ja", "yes", "1"}
    return strip_invisible(str(value)).strip()


def values_match(compare: str, pred: Any, gold: Any) -> bool:
    """True, wenn die Vorhersage den Gold-Wert trifft. Leere Werte treffen nur leere Werte."""
    if is_empty(gold) or is_empty(pred):
        return is_empty(gold) and is_empty(pred)
    if compare in ("name", "address"):
        return fuzzy_score(pred, gold, names=compare == "name") >= FUZZY_THRESHOLD
    if compare == "soft":
        return fuzzy_score(pred, gold) >= SOFT_THRESHOLD
    if compare == "amount":
        a, b = parse_amount(pred), parse_amount(gold)
        return a is not None and b is not None and abs(a - b) <= AMOUNT_TOLERANCE
    np, ng = normalize_value(compare, pred), normalize_value(compare, gold)
    return np is not None and np == ng


__all__ = [
    "AMOUNT_TOLERANCE",
    "FUZZY_THRESHOLD",
    "SOFT_THRESHOLD",
    "de_vat_check_digit",
    "format_amount",
    "fuzzy_score",
    "iban_valid",
    "is_empty",
    "norm_bic",
    "norm_iban",
    "norm_phone",
    "normalize_value",
    "parse_amount",
    "parse_date",
    "parse_time",
    "strip_invisible",
    "values_match",
    "vat_id_valid",
]
