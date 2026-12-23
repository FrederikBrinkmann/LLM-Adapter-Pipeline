"""Deterministische Prüfung der Werte, die das Sprachmodell ausgelesen hat.

Ungültige Werte werden nie still "korrigiert": Das Feld bekommt einen Hinweis (flags), seine
Sicherheit sinkt, und der Vorgang geht in die Prüfung (Grund check_failed).

Welche Prüfung greift, ergibt sich aus Feldtyp und Feldname (z. B. iban, bic, ust_id,
steuer_id, netto/mwst/brutto). Zusätzlich wird jeder Text-Wert, der wie eine IBAN aussieht,
nach ISO 13616 (Länge je Land, Prüfziffer mod 97) geprüft.
"""
from __future__ import annotations

import re
from datetime import date
from typing import Any

IBAN_LENGTHS = {
    "AD": 24, "AE": 23, "AL": 28, "AT": 20, "AZ": 28, "BA": 20, "BE": 16, "BG": 22, "BH": 22, "BR": 29, "BY": 28,
    "CH": 21, "CR": 22, "CY": 28, "CZ": 24, "DE": 22, "DK": 18, "DO": 28, "EE": 20, "EG": 29, "ES": 24, "FI": 18,
    "FO": 18, "FR": 27, "GB": 22, "GE": 22, "GI": 23, "GL": 18, "GR": 27, "GT": 28, "HR": 21, "HU": 28, "IE": 22,
    "IL": 23, "IQ": 23, "IS": 26, "IT": 27, "JO": 30, "KW": 30, "KZ": 20, "LB": 28, "LC": 32, "LI": 21, "LT": 20,
    "LU": 20, "LV": 21, "MC": 27, "MD": 24, "ME": 22, "MK": 19, "MR": 27, "MT": 31, "MU": 30, "NL": 18, "NO": 15,
    "PK": 24, "PL": 28, "PS": 29, "PT": 25, "QA": 29, "RO": 24, "RS": 22, "SA": 24, "SC": 31, "SE": 24, "SI": 19,
    "SK": 24, "SM": 27, "ST": 25, "SV": 28, "TL": 23, "TN": 24, "TR": 26, "UA": 29, "VA": 22, "VG": 24, "XK": 20,
}
IBAN_LIKE = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){2,7}(?:[ ]?[A-Z0-9]{1,4})?\b")
_BIC = re.compile(r"^[A-Z]{4}[A-Z]{2}[A-Z0-9]{2}(?:[A-Z0-9]{3})?$")
_VAT_DE = re.compile(r"^DE\d{9}$")
_VAT_EU = re.compile(r"^(?:AT U\d{8}|ATU\d{8}|BE[01]\d{9}|FR[A-Z0-9]{2}\d{9}|NL\d{9}B\d{2}|IT\d{11}|ES[A-Z0-9]\d{7}[A-Z0-9]|"
                     r"PL\d{10}|CHE\d{9}(?:MWST|TVA|IVA)?|LU\d{8}|DK\d{8}|SE\d{12}|CZ\d{8,10}|GB\d{9}|IE\d{7}[A-Z]{1,2})$")
_PHONE_CHARS = re.compile(r"^[+\d\s()/.\-]{4,40}$")
_EMAIL = re.compile(r"^[\w.+-]{1,64}@[\w-]{1,63}(?:\.[\w-]{1,63}){1,8}$")

FLAG_LABELS = {
    "iban_checksum": "IBAN: Prüfziffer falsch",
    "iban_length": "IBAN: Länge passt nicht zum Land",
    "bic_format": "BIC hat kein gültiges Format",
    "vat_id_format": "USt-IdNr. hat kein gültiges Format",
    "tax_id_format": "Steuer-ID ungültig",
    "amount_mismatch": "Netto + Steuer ergibt nicht Brutto",
    "amount_format": "Betrag ist keine Zahl",
    "date_implausible": "Datum unplausibel",
    "phone_format": "Telefonnummer unplausibel",
    "email_format": "E-Mail-Adresse ungültig",
    "not_in_source": "nicht in der Mail gefunden",
}


def compact(value: str) -> str:
    return re.sub(r"[\s-]", "", str(value)).upper()


def iban_problem(value: str) -> str | None:
    """None, wenn gültig; sonst iban_length oder iban_checksum."""
    iban = compact(value)
    if not re.fullmatch(r"[A-Z]{2}\d{2}[A-Z0-9]{8,30}", iban):
        return "iban_length"
    expected = IBAN_LENGTHS.get(iban[:2])
    if expected is None or len(iban) != expected:
        return "iban_length"
    rearranged = iban[4:] + iban[:4]
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return None if int(digits) % 97 == 1 else "iban_checksum"


def valid_iban(value: str) -> bool:
    return iban_problem(value) is None


def find_ibans(text: str) -> list[str]:
    """Gültige IBANs im Text (kompakt geschrieben)."""
    out = []
    for match in IBAN_LIKE.finditer((text or "").upper()[:200_000]):
        candidate = compact(match.group(0))
        for length in sorted({IBAN_LENGTHS.get(candidate[:2], 0)}, reverse=True):
            if length and len(candidate) >= length and valid_iban(candidate[:length]) and candidate[:length] not in out:
                out.append(candidate[:length])
    return out


def tax_id_ok(value: str) -> bool:
    """Steuerliche Identifikationsnummer (11 Ziffern, Prüfziffer nach ISO 7064 MOD 11,10)."""
    digits = re.sub(r"\D", "", str(value))
    if len(digits) != 11 or digits[0] == "0":
        return False
    product = 10
    for ch in digits[:10]:
        total = (int(ch) + product) % 10 or 10
        product = (total * 2) % 11
    check = (11 - product) % 10
    return check == int(digits[10])


def _number(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    try:
        from ..pipeline.values import parse_number

        return parse_number(value)
    except Exception:  # noqa: BLE001
        return None


def _kind(name: str, ftype: str) -> str | None:
    n = name.lower()
    if "iban" in n:
        return "iban"
    if n in ("bic", "swift") or n.endswith(("_bic", "_swift")) or n.startswith(("bic_", "swift_")):
        return "bic"
    if any(k in n for k in ("ust_id", "ustid", "vat_id", "vat_number", "umsatzsteuer_id", "ust_idnr")):
        return "vat_id"
    if any(k in n for k in ("steuer_id", "tax_id", "steueridentifikation")):
        return "tax_id"
    if ftype == "phone" or any(k in n for k in ("telefon", "phone", "mobil", "handy")):
        return "phone"
    if ftype == "email" or n.endswith("email") or n.endswith("e_mail"):
        return "email"
    if ftype == "date":
        return "date"
    return None


def _amount_role(name: str) -> str | None:
    n = name.lower()
    if any(k in n for k in ("mwst", "vat_amount", "ust_betrag", "steuerbetrag", "tax_amount", "umsatzsteuerbetrag")):
        return "vat"
    if "netto" in n or n.startswith("net_") or n == "net" or n.endswith("_net"):
        return "net"
    if any(k in n for k in ("brutto", "gross", "gesamtbetrag", "total_amount", "endbetrag")):
        return "gross"
    return None


def check_value(name: str, ftype: str, value: Any, today: date | None = None) -> list[str]:
    if value is None or value == "" or isinstance(value, (list, dict)):
        return []
    flags: list[str] = []
    kind = _kind(name, ftype)
    text = str(value).strip()
    if kind == "iban":
        problem = iban_problem(text)
        if problem:
            flags.append(problem)
    elif kind == "bic" and not _BIC.match(compact(text)):
        flags.append("bic_format")
    elif kind == "vat_id":
        vat = compact(text)
        if not (_VAT_DE.match(vat) or _VAT_EU.match(vat)):
            flags.append("vat_id_format")
    elif kind == "tax_id" and not tax_id_ok(text):
        flags.append("tax_id_format")
    elif kind == "phone":
        digits = re.sub(r"\D", "", text)
        if not _PHONE_CHARS.match(text) or not 6 <= len(digits) <= 15:
            flags.append("phone_format")
    elif kind == "email" and not _EMAIL.match(text):
        flags.append("email_format")
    elif kind == "date":
        try:
            year = int(text[:4])
        except ValueError:
            year = 0
        current = (today or date.today()).year
        if not 1900 <= year <= current + 30:
            flags.append("date_implausible")
    if kind not in ("iban",) and isinstance(value, str):
        for match in IBAN_LIKE.finditer(text.upper()):
            candidate = compact(match.group(0))
            if candidate[:2] in IBAN_LENGTHS and len(candidate) >= 15 and iban_problem(candidate):
                flags.append("iban_checksum" if len(candidate) == IBAN_LENGTHS[candidate[:2]] else "iban_length")
                break
    return flags


def check_fields(fields: dict[str, Any], types: dict[str, str], today: date | None = None) -> dict[str, list[str]]:
    """Hinweise je Feld. fields: Name -> Wert; types: Name -> Feldtyp aus dem Anwendungsfall."""
    flags = {name: check_value(name, types.get(name, "string"), value, today) for name, value in fields.items()}
    amounts = {}
    for name, value in fields.items():
        role = _amount_role(name)
        if role and value not in (None, ""):
            number = _number(value)
            if number is None:
                flags[name] = [*flags.get(name, []), "amount_format"]
            else:
                amounts.setdefault(role, (name, number))
    if {"net", "vat", "gross"} <= set(amounts):
        net, vat, gross = amounts["net"][1], amounts["vat"][1], amounts["gross"][1]
        if abs(net + vat - gross) > max(0.02, abs(gross) * 0.005):
            for role in ("net", "vat", "gross"):
                name = amounts[role][0]
                flags[name] = [*flags.get(name, []), "amount_mismatch"]
    return {name: items for name, items in flags.items() if items}


__all__ = ["FLAG_LABELS", "IBAN_LENGTHS", "check_fields", "check_value", "compact", "find_ibans", "iban_problem",
           "tax_id_ok", "valid_iban"]
