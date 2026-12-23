"""Hochrisiko-Regeln: Bankverbindungen, Zahlungen und Löschungen gehen immer an einen Menschen.

- Bankverbindung: eine IBAN in der Mail, die von der für diesen Absender bekannten abweicht oder
  zum ersten Mal auftaucht; eine Kategorie oder Formulierung, die eine Änderung der Bankverbindung
  meint; jede IBAN von einem Absender, dessen Identität nicht bestätigt ist (kein gültiges
  DKIM/DMARC/S/MIME). Freigabe nur mit der Bestätigung, dass die Bankverbindung über einen zweiten
  Kanal geprüft wurde (bekannte Telefonnummer aus den Stammdaten, nicht aus der Mail).
- Zahlungen und Löschungen: Kategorien, deren Schlüssel oder Bezeichnung danach klingen, liefern
  nie automatisch aus.
"""
from __future__ import annotations

import re
from typing import Any

from .validation import find_ibans

_PAYMENT = re.compile(r"zahlung|payment|überweis|ueberweis|transfer|refund|erstattung|auszahl|bankverbindung|"
                      r"kontoverbindung|bank_?details|iban|lastschrift|sepa", re.I)
_DELETION = re.compile(r"lösch|loesch|delet|erasure|vergessenwerden|art\.? ?17", re.I)
_BANK_CHANGE = re.compile(r"bankverbindung|kontoverbindung|bank_?change|iban|bank_?details|kontowechsel|kontoänderung", re.I)

RISK_LABELS = {
    "bank_change_category": "Kategorie betrifft die Bankverbindung",
    "bank_change_text": "Mail kündigt eine neue Bankverbindung an",
    "iban_differs_known": "IBAN weicht von der bekannten IBAN dieses Absenders ab",
    "iban_unverified_sender": "IBAN von einem Absender, dessen Identität nicht bestätigt ist",
    "iban_first_seen": "IBAN taucht zum ersten Mal auf",
    "payment_action": "Zahlungen werden nie automatisch ausgelöst",
    "deletion_action": "Löschungen werden nie automatisch ausgelöst",
}


# Diese Gründe verlangen bei der Freigabe die Bestätigung "über zweiten Kanal verifiziert"
BANK_CODES = frozenset({"bank_change_category", "bank_change_text", "iban_differs_known", "iban_unverified_sender",
                        "iban_first_seen"})
SECOND_CHANNEL_HINT = ("Bankverbindung nie aus der Mail übernehmen: über einen zweiten Kanal bestätigen, z. B. "
                       "Rückruf unter der bekannten Nummer aus den Stammdaten, nicht unter einer Nummer aus der Mail.")


def needs_bank_verification(job_security: dict[str, Any] | None) -> bool:
    risk_codes = ((job_security or {}).get("policy") or {}).get("risk") or []
    return bool(BANK_CODES & set(risk_codes))


def sender_verified(trust: dict[str, Any] | None) -> bool:
    """Identität kryptografisch bestätigt: DKIM passend zur Domain, DMARC bestanden oder S/MIME gültig."""
    if not trust:
        return False
    checks = trust.get("checks") or {}
    dkim = checks.get("dkim") or {}
    if any(s.get("result") == "pass" and s.get("aligned") for s in dkim.get("signatures") or []):
        return True
    if (checks.get("dmarc") or {}).get("result") == "pass":
        return True
    smime = checks.get("smime") or {}
    return bool(smime.get("valid") and smime.get("chain_trusted") and smime.get("matches_from"))


def assess(*, category_key: str | None, category_label: str | None, text: str, field_values: dict[str, Any],
           injection_reasons: list[str], known_ibans: set[str], trust: dict[str, Any] | None) -> list[str]:
    codes: list[str] = []
    category = f"{category_key or ''} {category_label or ''}"
    if _BANK_CHANGE.search(category):
        codes.append("bank_change_category")
    if "bank_change" in injection_reasons:
        codes.append("bank_change_text")
    ibans = set(find_ibans(text))
    for value in field_values.values():
        if isinstance(value, str):
            ibans.update(find_ibans(value))
    if ibans and known_ibans and not ibans <= known_ibans:
        codes.append("iban_differs_known")
    elif ibans and not known_ibans:
        codes.append("iban_first_seen")
    if ibans and not sender_verified(trust):
        codes.append("iban_unverified_sender")
    if _PAYMENT.search(category) or "payment_request" in injection_reasons:
        codes.append("payment_action")
    if _DELETION.search(category):
        codes.append("deletion_action")
    return list(dict.fromkeys(codes))


__all__ = ["BANK_CODES", "RISK_LABELS", "SECOND_CHANNEL_HINT", "assess", "needs_bank_verification",
           "sender_verified"]
