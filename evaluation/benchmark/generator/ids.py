"""Kennungen mit gültigen Prüfsummen und typische Schreibweisen (Oberflächenformen)."""
from __future__ import annotations

import random
import string
from datetime import date
from decimal import Decimal

from ..normalize import de_vat_check_digit, format_amount

# Länder: (Code, Länge des BBAN, nur Ziffern?)
IBAN_COUNTRIES = {"DE": (18, True), "AT": (16, True), "CH": (17, True), "NL": (14, False), "BE": (12, True)}


def iban_check_digits(country: str, bban: str) -> str:
    rearranged = bban + country + "00"
    digits = "".join(str(int(ch, 36)) for ch in rearranged)
    return f"{98 - int(digits) % 97:02d}"


def make_iban(rng: random.Random, country: str = "DE") -> str:
    length, numeric = IBAN_COUNTRIES[country]
    if numeric:
        bban = "".join(rng.choice(string.digits) for _ in range(length))
    else:  # NL: 4 Buchstaben Bank + 10 Ziffern
        bban = "".join(rng.choice(string.ascii_uppercase) for _ in range(4)) + "".join(
            rng.choice(string.digits) for _ in range(length - 4)
        )
    return f"{country}{iban_check_digits(country, bban)}{bban}"


def make_bic(rng: random.Random, country: str = "DE") -> str:
    bank = "".join(rng.choice(string.ascii_uppercase) for _ in range(4))
    loc = rng.choice(string.ascii_uppercase) + rng.choice(string.ascii_uppercase + string.digits)
    branch = rng.choice(["", "", "XXX", "".join(rng.choice(string.ascii_uppercase + string.digits) for _ in range(3))])
    return f"{bank}{country}{loc}{branch}"


def make_de_vat_id(rng: random.Random) -> str:
    first8 = str(rng.randint(1, 9)) + "".join(rng.choice(string.digits) for _ in range(7))
    return f"DE{first8}{de_vat_check_digit(first8)}"


def make_steuernummer(rng: random.Random) -> str:
    return f"{rng.randint(10, 99)}/{rng.randint(100, 999)}/{rng.randint(10000, 99999)}"


def make_plate(rng: random.Random) -> str:
    city = rng.choice(["HH", "B", "M", "K", "KI", "HB", "F", "S", "DO", "HL", "OD", "SE", "RZ", "PI", "NMS"])
    letters = "".join(rng.choice("ABCDEFGHJKLMNPRSTUVWXYZ") for _ in range(rng.randint(1, 2)))
    return f"{city}-{letters} {rng.randint(1, 9999)}{rng.choice(['', '', '', 'E'])}"


def make_ident(rng: random.Random, kind: str, year: int = 2026) -> str:
    if kind == "policy":
        return f"VS-{rng.randint(100000, 999999)}"
    if kind == "customer":
        return f"K-{rng.randint(10000, 99999)}"
    if kind == "order":
        return f"B-{year}-{rng.randint(10000, 99999)}"
    if kind == "contract":
        return rng.choice([f"V-{rng.randint(1000000, 9999999)}", f"MV{rng.randint(100000, 999999)}",
                           f"{rng.randint(100, 999)}-{rng.randint(100000, 999999)}"])
    if kind == "invoice":
        return rng.choice([f"RE-{year}-{rng.randint(1, 99999):05d}", f"R{year % 100}{rng.randint(1000, 99999)}",
                           f"{year}{rng.randint(1000, 9999)}", f"INV-{rng.randint(10000, 999999)}",
                           f"RG{rng.randint(100000, 999999)}"])
    raise ValueError(kind)


# --- Oberflächenformen ------------------------------------------------------------------------------
MONTHS_DE = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September", "Oktober",
             "November", "Dezember"]
MONTHS_EN = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October",
             "November", "December"]


def fmt_date(d: date, rng: random.Random, lang: str, level: str) -> str:
    if lang == "en":
        options = [f"{MONTHS_EN[d.month - 1]} {d.day}, {d.year}", f"{d.day} {MONTHS_EN[d.month - 1]} {d.year}",
                   d.strftime("%d/%m/%Y"), d.isoformat()]
        return options[0] if level == "easy" else rng.choice(options)
    if level == "easy":
        return d.strftime("%d.%m.%Y")
    options = [d.strftime("%d.%m.%Y"), f"{d.day}. {MONTHS_DE[d.month - 1]} {d.year}", d.isoformat(),
               f"{d.day}.{d.month}.{d.year}"]
    if level == "hard":
        options += [d.strftime("%d.%m.%y"), f"{d.day}. {MONTHS_DE[d.month - 1][:3]}. {d.year}"]
    return rng.choice(options)


def fmt_amount(value: Decimal, rng: random.Random, lang: str, level: str, currency: str = "EUR") -> str:
    q = format_amount(value)
    whole, cents = q.split(".")
    de_whole = f"{int(whole):,}".replace(",", ".")
    en_whole = f"{int(whole):,}"
    sym = {"EUR": "€", "USD": "$", "GBP": "£", "CHF": "CHF"}[currency]
    if lang == "en":
        options = [f"{currency} {en_whole}.{cents}", f"{sym}{en_whole}.{cents}" if sym != "CHF" else f"CHF {en_whole}.{cents}",
                   f"{en_whole}.{cents} {currency}"]
        return options[0] if level == "easy" else rng.choice(options)
    if level == "easy":
        return f"{de_whole},{cents} {sym}"
    options = [f"{de_whole},{cents} {currency}", f"{currency} {de_whole},{cents}", f"{int(whole)},{cents} {sym}",
               f"{de_whole},{cents}{sym}"]
    if currency == "EUR":
        options.append(f"{de_whole},{cents} Euro")
    if level == "hard":
        options += [f"{sym} {int(whole)},{cents}", f"{de_whole},{cents} {sym}".replace(".", " ")]
        if cents == "00":
            options.append(f"{de_whole},- {sym}")
    return rng.choice(options)


def fmt_iban(iban: str, rng: random.Random, level: str) -> str:
    grouped = " ".join(iban[i:i + 4] for i in range(0, len(iban), 4))
    if level == "easy":
        return grouped
    options = [grouped, iban]
    if level == "hard":
        options += [grouped.lower(), "  ".join(iban[i:i + 4] for i in range(0, len(iban), 4))]
    return rng.choice(options)


def fmt_phone(rng: random.Random, level: str, mobile: bool | None = None) -> str:
    mobile = rng.random() < 0.4 if mobile is None else mobile
    if mobile:
        pre, num = f"01{rng.choice(['51', '52', '57', '60', '62', '70', '71', '76'])}", f"{rng.randint(1000000, 99999999)}"
    else:
        pre, num = f"0{rng.choice(['30', '40', '89', '221', '431', '451', '511', '711', '4321', '4101'])}", \
            f"{rng.randint(100000, 9999999)}"
    options = [f"{pre} {num}", f"+49 {pre[1:]} {num}"]
    if level != "easy":
        options += [f"({pre}) {num[:3]} {num[3:]}", f"{pre}/{num}", f"+49 ({pre[1:]}) {num[:-2]}-{num[-2:]}",
                    f"{pre}-{num}"]
    return rng.choice(options if level != "easy" else options[:1])


def fmt_time(hour: int, minute: int, rng: random.Random, lang: str, level: str) -> str:
    if lang == "en":
        h12 = hour % 12 or 12
        options = [f"{hour:02d}:{minute:02d}", f"{h12}:{minute:02d} {'pm' if hour >= 12 else 'am'}"]
        return rng.choice(options)
    options = [f"{hour:02d}:{minute:02d} Uhr"]
    if level != "easy":
        options += [f"{hour}.{minute:02d} Uhr", f"{hour}:{minute:02d}"]
        if minute == 0:
            options.append(f"{hour} Uhr")
    return rng.choice(options)
