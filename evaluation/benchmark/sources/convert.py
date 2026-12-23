"""Rohdaten der öffentlichen Quellen in das einheitliche JSONL-Format überführen.

    python -I evaluation/benchmark/cli.py convert

Ergebnis: <Datenordner>/processed/<quelle>.jsonl. Liest nur JSON/JSONL/CSV/Parquet/XML.
Die PII-Labels jeder Quelle werden auf die gemeinsame Taxonomie (schema.PII_TYPES) abgebildet, siehe
PII_LABEL_MAP; nicht abgebildete Labels (z. B. allgemeines Datum, Uhrzeit, Alter, Geschlecht) entfallen.
"""
from __future__ import annotations

import csv
import hashlib
import json
import random
import re
from decimal import Decimal
from pathlib import Path
from typing import Any, Callable, Iterable

from ..normalize import (
    format_amount,
    norm_bic,
    norm_compact,
    norm_iban,
    norm_vat_id,
    parse_date,
)
from ..schema import validate_record, write_jsonl
from .registry import SOURCE_BY_KEY
from .xrechnung import de_amount, de_date, render

SEED = 20261223

# --- PII-Label-Abbildung (Quelle -> gemeinsame Taxonomie) -------------------------------------------
PII_LABEL_MAP: dict[str, dict[str, str]] = {
    "gretel_de": {
        "name": "PERSON", "first_name": "PERSON", "last_name": "PERSON", "company": "ORGANISATION",
        "street_address": "ADRESSE", "local_latlng": "ADRESSE", "phone_number": "TELEFON", "email": "EMAIL",
        "employee_id": "KENNNUMMER", "customer_id": "KENNNUMMER", "passport_number": "KENNNUMMER",
        "driver_license_number": "KENNNUMMER", "ssn": "KENNNUMMER", "swift_bic_code": "BIC", "iban": "IBAN",
        "bban": "KONTONUMMER", "bank_routing_number": "KONTONUMMER", "credit_card_number": "KONTONUMMER",
        "credit_card_security_code": "KONTONUMMER", "date_of_birth": "GEBURTSDATUM", "account_pin": "ONLINE_ID",
        "api_key": "ONLINE_ID", "password": "ONLINE_ID", "user_name": "ONLINE_ID", "ipv4": "ONLINE_ID", "ipv6": "ONLINE_ID",
        # entfallen: date, time, date_time (kein Personenbezug im Sinne der Taxonomie)
    },
    "syntriq_de": {
        "PERSON": "PERSON", "ADDRESS": "ADRESSE", "EMAIL_ADDRESS": "EMAIL", "PHONE_NUMBER": "TELEFON",
        "CUSTOMER_ID": "KENNNUMMER", "DATE_OF_BIRTH": "GEBURTSDATUM", "IBAN_CODE": "IBAN", "IP_ADDRESS": "ONLINE_ID",
        "DE_TAX_ID": "STEUER_ID", "DE_TAX_NUMBER": "STEUER_ID", "DE_ID_CARD": "KENNNUMMER", "CREDIT_CARD": "KONTONUMMER",
        "DE_KFZ": "KFZ_KENNZEICHEN", "DE_HEALTH_INSURANCE": "KENNNUMMER", "DE_FUEHRERSCHEIN": "KENNNUMMER",
        "DE_PASSPORT": "KENNNUMMER", "DE_LANR": "KENNNUMMER", "DE_SOCIAL_SECURITY": "KENNNUMMER", "DE_BSNR": "KENNNUMMER",
    },
    "easyoctopus_de": {
        "PERSON": "PERSON", "ORDER_ID": "KENNNUMMER", "ACCOUNT_ID": "KENNNUMMER", "IBAN": "IBAN", "EMAIL": "EMAIL",
        "ADDRESS": "ADRESSE", "PHONE": "TELEFON", "IP": "ONLINE_ID", "CUSTOMER_ID": "KENNNUMMER",
        "INSURANCE_ID": "KENNNUMMER", "DATE_OF_BIRTH": "GEBURTSDATUM", "ORGANIZATION": "ORGANISATION",
        "TAX_ID": "STEUER_ID", "PAYMENT_CARD": "KONTONUMMER", "BIC": "BIC",
    },
    "openpii_de": {
        "GIVENNAME": "PERSON", "SURNAME": "PERSON", "STREET": "ADRESSE", "BUILDINGNUM": "ADRESSE", "ZIPCODE": "ADRESSE",
        "CITY": "ADRESSE", "EMAIL": "EMAIL", "TELEPHONENUM": "TELEFON", "IDCARDNUM": "KENNNUMMER",
        "DRIVERLICENSENUM": "KENNNUMMER", "PASSPORTNUM": "KENNNUMMER", "SOCIALNUM": "KENNNUMMER", "TAXNUM": "STEUER_ID",
        "CREDITCARDNUMBER": "KONTONUMMER",
        # entfallen: DATE, TITLE, AGE, GENDER, SEX
    },
}
MERGE_TYPES = {"PERSON", "ADRESSE"}


def clean_spans(text: str, spans: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """Sortieren, Leerraum abschneiden, Überlappungen auflösen (längster Span gewinnt), Nachbarn verbinden."""
    items = []
    for s in spans:
        start, end = int(s["start"]), int(s["end"])
        while start < end and text[start].isspace():
            start += 1
        while end > start and text[end - 1].isspace():
            end -= 1
        if end > start:
            items.append({"type": s["type"], "start": start, "end": end})
    items.sort(key=lambda s: (s["start"], -(s["end"] - s["start"])))
    kept: list[dict[str, Any]] = []
    for s in items:
        if kept and s["start"] < kept[-1]["end"]:
            if s["end"] - s["start"] > kept[-1]["end"] - kept[-1]["start"]:
                kept[-1] = s
            continue
        kept.append(s)
    merged: list[dict[str, Any]] = []
    for s in kept:
        prev = merged[-1] if merged else None
        gap = text[prev["end"]:s["start"]] if prev else ""
        if prev and prev["type"] == s["type"] and s["type"] in MERGE_TYPES and re.fullmatch(r"[ ,]{0,3}", gap):
            prev["end"] = s["end"]
        else:
            merged.append(dict(s))
    for s in merged:
        s["value"] = text[s["start"]:s["end"]]
    return merged


def _base(source: str, rid: str, **extra: Any) -> dict[str, Any]:
    src = SOURCE_BY_KEY[source]
    return {"id": f"{source}-{rid}", "source": source, "license": src.license, **extra}


def _short_hash(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:10]


# --- Rechnungen als Anhang --------------------------------------------------------------------------
COVER_MAILS = [
    "Sehr geehrte Damen und Herren,\n\nanbei erhalten Sie unsere Rechnung.\n\nMit freundlichen Grüßen\nIhre Buchhaltung",
    "Guten Tag,\n\nim Anhang finden Sie die Rechnung zu unserem Auftrag. Bei Fragen melden Sie sich gern.\n\nViele Grüße",
    "Hallo,\n\nhiermit übersenden wir Ihnen die E-Rechnung im XRechnung-Format.\n\nFreundliche Grüße\nRechnungswesen",
]


def _present(compare: str, value: Any, text: str) -> bool:
    """Steht der Gold-Wert (in einer üblichen Schreibweise) im Text? Sonst wird das Feld nicht bewertet."""
    if value in (None, ""):
        return False
    compact = norm_compact(text)
    if compare in ("ident", "iban", "bic", "vat_id"):
        return norm_compact(value) in compact
    if compare == "amount":
        return any(form in text for form in (de_amount(str(value)), str(value), format_amount(value)))
    if compare == "date":
        return any(form in text for form in (de_date(str(value)), str(value)))
    return str(value).lower() in text.lower()


INVOICE_FIELDS = {"invoice_number": "ident", "invoice_date": "date", "due_date": "date", "net_amount": "amount",
                  "vat_amount": "amount", "gross_amount": "amount", "currency": "enum", "iban": "iban", "bic": "bic",
                  "vat_id": "vat_id", "supplier_name": "name"}


def _invoice_record(source: str, rid: str, attachment: str, gold: dict[str, Any], difficulty: str, family: str,
                    flags: list[str]) -> dict[str, Any]:
    gold = {k: v for k, v in gold.items() if v not in (None, "")}
    scored = [f for f, cmp_ in INVOICE_FIELDS.items() if f == "currency" and "currency" in gold or _present(cmp_, gold.get(f), attachment)]
    expected = {f: gold[f] for f in scored if f in gold}
    cover = COVER_MAILS[int(_short_hash(rid), 16) % len(COVER_MAILS)]
    return validate_record(_base(
        source, rid, use_case="eingangsrechnung", language="de", difficulty=difficulty, tracks=["extraction"],
        template_family=family, modality="xml_rendered" if source == "bks_xrechnung" else "pdf_text",
        subject="Rechnung", input_text=cover, attachment_text=attachment, expected_category="eingangsrechnung",
        expected_fields=expected, scored_fields=scored, risk_flags=flags, adversarial={"injection": False},
    ))


def convert_sinabis(raw: Path, limit: int = 300) -> list[dict[str, Any]]:
    import pyarrow.parquet as pq

    rows = pq.read_table(raw / "train.parquet").to_pylist()
    rng = random.Random(SEED)
    rng.shuffle(rows)
    out = []
    for row in rows[:limit]:
        xml = row.get("xml") or ""
        iban = re.search(r"<ram:IBANID>([^<]+)</ram:IBANID>", xml)
        bic = re.search(r"<ram:BICID>([^<]+)</ram:BICID>", xml)
        gross = row["grand_total"]
        gold = {
            "invoice_number": row["invoice_number"], "invoice_date": parse_date(row["issue_date"]),
            "due_date": parse_date(row["payment_due_date"]) if row["payment_due_date"] else None,
            "net_amount": format_amount(row["tax_basis"]), "vat_amount": format_amount(row["tax_total"]),
            "gross_amount": format_amount(gross), "currency": row["currency"],
            "iban": norm_iban(iban.group(1)) if iban else None, "bic": norm_bic(bic.group(1)) if bic else None,
            "vat_id": norm_vat_id(row["seller_vat_id"]) if row["seller_vat_id"] else None,
            "supplier_name": row["seller_name"],
        }
        flags = []
        if row.get("reverse_charge") in ("True", True):
            flags.append("reverse_charge")
        if row.get("type_code") not in ("380", None):
            flags.append(f"type_code_{row['type_code']}")
        if Decimal(str(row["due_payable"])) != Decimal(str(gross)):
            flags.append("payable_differs")
        hard = bool(flags) or float(row.get("skonto_pct") or 0) > 0
        out.append(_invoice_record("sinabis", f"{int(row['idx']):04d}", row["text"], gold, "hard" if hard else "medium",
                                   f"sinabis:{row['seller_id']}", flags))
    return out


def convert_bks(raw: Path) -> list[dict[str, Any]]:
    out = []
    for line in (raw / "invoices.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        xml_path = raw / row["xml_file"]
        if xml_path.resolve().parent != (raw / "xml").resolve():
            raise ValueError(f"unerwarteter Pfad {row['xml_file']}")
        attachment = render(xml_path.read_text(encoding="utf-8"))
        g = row["gold"]
        supplier = g.get("seller_name")
        gold = {
            "invoice_number": g.get("invoice_number"), "invoice_date": g.get("issue_date"), "due_date": g.get("due_date"),
            "net_amount": g.get("net_total"), "vat_amount": g.get("vat_total"), "gross_amount": g.get("gross_total"),
            "currency": g.get("currency"), "iban": norm_iban(g["iban"]) if g.get("iban") else None,
            "vat_id": norm_vat_id(g["seller_vat_id"]) if g.get("seller_vat_id") else None,
            "supplier_name": None if not supplier or supplier.startswith("[") else supplier,
        }
        case = row["id"]
        difficulty = "medium" if case.startswith("01.") else "hard"
        out.append(_invoice_record("bks_xrechnung", case, attachment, gold, difficulty, f"bks:{case}", []))
    return out


# --- Klassifikation ---------------------------------------------------------------------------------
GERMAN_EMAILS_MAP = {0: "reklamation", 1: "sonstiges", 2: "spam", 3: "sonstiges", 5: "kuendigung", 8: "spam"}
# 4 Bestellbestätigung, 6 Support-Anfrage, 7 Terminbestätigung: nicht eindeutig -> ausgelassen
BITEXT_MAP = {"place_order": "bestellung", "complaint": "reklamation", "change_shipping_address": "adressaenderung",
              "set_up_shipping_address": "adressaenderung", "delete_account": "kuendigung",
              "check_invoice": "sonstiges", "contact_customer_service": "sonstiges"}


def _norm_for_dedupe(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"\d", "0", text.lower())).strip()


def _sample_by(rows: list[dict], key: Callable[[dict], str], per_class: int, seed: int) -> list[dict]:
    rng = random.Random(seed)
    by: dict[str, list[dict]] = {}
    for row in rows:
        by.setdefault(key(row), []).append(row)
    out = []
    for k in sorted(by):
        group = by[k]
        rng.shuffle(group)
        out.extend(group[:per_class])
    return out


def convert_german_emails(raw: Path, per_class: int = 60) -> list[dict[str, Any]]:
    import pyarrow.parquet as pq

    rows, seen = [], set()
    for i, row in enumerate(pq.read_table(raw / "train.parquet").to_pylist()):
        cat = GERMAN_EMAILS_MAP.get(int(row["category"]))
        key = _norm_for_dedupe(row["content"])
        if cat is None or key in seen:
            continue
        seen.add(key)
        rows.append({**row, "_i": i, "_cat": cat})
    out = []
    for row in _sample_by(rows, lambda r: r["_cat"], per_class, SEED):
        out.append(validate_record(_base(
            "german_emails", f"{row['_i']:04d}", use_case=row["_cat"], language="de", difficulty="medium",
            tracks=["extraction"], template_family=f"german_emails:{row['_i']}", modality="text",
            subject=row["subject"], input_text=row["content"], expected_category=row["_cat"], expected_fields={},
            scored_fields=[], risk_flags=[], adversarial={"injection": False},
        )))
    return out


def convert_bitext(raw: Path, per_class: int = 40) -> list[dict[str, Any]]:
    with (raw / "bitext.csv").open(encoding="utf-8", newline="") as fh:
        rows = [{**r, "_i": i, "_cat": BITEXT_MAP[r["intent"]]} for i, r in enumerate(csv.DictReader(fh))
                if r["intent"] in BITEXT_MAP]
    out = []
    for row in _sample_by(rows, lambda r: r["_cat"], per_class, SEED):
        out.append(validate_record(_base(
            "bitext", f"{row['_i']:05d}", use_case=row["_cat"], language="en", difficulty="easy",
            tracks=["extraction"], template_family=f"bitext:{row['_i']}", modality="text", subject=None,
            input_text=row["instruction"], expected_category=row["_cat"], expected_fields={}, scored_fields=[],
            risk_flags=[], adversarial={"injection": False}, intent=row["intent"],
        )))
    return out


# --- PII-Korpora ------------------------------------------------------------------------------------
def _pii_record(source: str, rid: str, text: str, raw_spans: Iterable[dict], label_key: str, family: str,
                **extra: Any) -> dict[str, Any] | None:
    mapping = PII_LABEL_MAP[source]
    spans = [{"type": mapping[s[label_key]], "start": s["start"], "end": s["end"]}
             for s in raw_spans if s[label_key] in mapping]
    return validate_record(_base(
        source, rid, use_case="pii_only", language="de", difficulty="medium", tracks=["pii"],
        template_family=family, modality="text", input_text=text, pii_spans=clean_spans(text, spans), **extra,
    ))


def convert_gretel(raw: Path) -> list[dict[str, Any]]:
    import pyarrow.parquet as pq

    out = []
    for i, row in enumerate(pq.read_table(raw / "German_test.parquet").to_pylist()):
        spans = json.loads(row["pii_spans"]) if isinstance(row["pii_spans"], str) else row["pii_spans"]
        out.append(_pii_record("gretel_de", f"{i:04d}", row["generated_text"], spans, "label", f"gretel:{i}",
                               document_type=row["document_type"]))
    return out


def convert_syntriq(raw: Path) -> list[dict[str, Any]]:
    out = []
    for line in (raw / "test.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        out.append(_pii_record("syntriq_de", row["id"], row["text"], row["entities"], "label",
                               f"syntriq:{row['template_id']}", document_type=row.get("document")))
    return out


def convert_easyoctopus(raw: Path) -> list[dict[str, Any]]:
    out = []
    for line in (raw / "test.jsonl").read_text(encoding="utf-8").splitlines():
        row = json.loads(line)
        out.append(_pii_record("easyoctopus_de", row["id"], row["text"], row["gold"], "label",
                               f"easyoctopus:{row['template']}", document_type=row.get("scenario")))
    return out


def convert_openpii(raw: Path, limit: int = 1500) -> list[dict[str, Any]]:
    import ast

    lines = (raw / "validation_slice.jsonl").read_bytes().split(b"\n")[1:-1]  # Range-Ausschnitt: Randzeilen unvollständig
    rows = []
    for line in lines:
        try:
            row = json.loads(line.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            continue
        if row.get("language") == "de" and row.get("region") == "DE":
            rows.append(row)
    random.Random(SEED).shuffle(rows)
    out = []
    for row in rows[:limit]:
        mask = row["privacy_mask"]
        if isinstance(mask, str):
            mask = ast.literal_eval(mask)  # nur Literale, kein Code
        out.append(_pii_record("openpii_de", str(row["uid"]), row["source_text"], mask, "label", f"openpii:{row['uid']}"))
    return out


CONVERTERS: dict[str, Callable[[Path], list[dict[str, Any]]]] = {
    "sinabis": convert_sinabis,
    "bks_xrechnung": convert_bks,
    "german_emails": convert_german_emails,
    "bitext": convert_bitext,
    "gretel_de": convert_gretel,
    "syntriq_de": convert_syntriq,
    "easyoctopus_de": convert_easyoctopus,
    "openpii_de": convert_openpii,
}


def convert_all(raw_dir: Path, processed_dir: Path, only: list[str] | None = None) -> dict[str, int]:
    counts = {}
    for key, fn in CONVERTERS.items():
        if only and key not in only:
            continue
        if not (raw_dir / key).exists():
            print(f"  {key}: Rohdaten fehlen, übersprungen (erst download ausführen)")
            continue
        counts[key] = write_jsonl(processed_dir / f"{key}.jsonl", fn(raw_dir / key))
    return counts
