"""Beispielmails der Demo mit aufgezeichneten Modellantworten.

Der Mock-Provider spielt diese Antworten ab, damit die Demo ohne Netz und immer gleich läuft.
Mit echtem Modell entstehen neue Antworten; mit LLM_PIPELINE_LLM_RECORD_DIR lassen sie sich
als zusätzliche Aufnahmen speichern. Alle Namen und Daten sind frei erfunden.
"""
from __future__ import annotations

from typing import Any


def v(value: Any, evidence: str | None = None, confidence: str = "high") -> dict[str, Any]:
    return {"value": value, "evidence": evidence, "confidence": confidence}


NONE = v(None, None, "high")

SAMPLES: dict[str, list[dict[str, Any]]] = {
    "versicherung-schaden": [
        {
            "title": "Wasserschaden im Keller",
            "subject": "Wasserschaden Keller – VS-482913",
            "sender_name": "Familie Aydin",
            "sender_email": "s.aydin@example.org",
            "text": (
                "Guten Tag,\n\nam 14.12.2026 ist bei uns im Keller ein Rohr geplatzt. Das Wasser stand etwa "
                "10 cm hoch, die Waschmaschine und mehrere Regale sind beschädigt. Ein Installateur hat den "
                "Schaden auf ca. 4.800 Euro geschätzt.\n\nUnsere Police lautet VS-482913. Sie erreichen mich "
                "unter 0431 556 210.\n\nAdresse: Lornsenstraße 12, 24105 Kiel\n\nViele Grüße\nSelin Aydin"
            ),
            "classify": {"category": "damage", "confidence": "high", "reason": "Rohrbruch mit Sachschaden im Keller"},
            "extract": {
                "summary": "Wasserschaden im Keller durch geplatztes Rohr, ca. 4.800 Euro",
                "fields": {
                    "claimant_name": v("Selin Aydin", "Selin Aydin"),
                    "claimant_email": v("s.aydin@example.org", "s.aydin@example.org", "medium"),
                    "claimant_phone": v("0431 556 210", "0431 556 210"),
                    "policy_number": v("VS-482913", "Unsere Police lautet VS-482913"),
                    "incident_date": v("2026-12-14", "am 14.12.2026"),
                    "incident_location": v("Lornsenstraße 12, 24105 Kiel", "Lornsenstraße 12, 24105 Kiel"),
                    "description": v("Im Keller ist ein Rohr geplatzt, Waschmaschine und Regale sind beschädigt.",
                                     "im Keller ein Rohr geplatzt", "high"),
                    "claim_amount": v(4800, "auf ca. 4.800 Euro geschätzt"),
                    "damage_type": v("wasser", "ein Rohr geplatzt"),
                },
            },
        },
        {
            "title": "Auffahrunfall mit fremdem Auto",
            "subject": "Unfall auf dem Parkplatz",
            "sender_name": "Jonas Petersen",
            "sender_email": "jonas.petersen@example.net",
            "text": (
                "Hallo,\n\nich bin gestern, am 17.12.2026, beim Ausparken am Sophienhof in Kiel gegen einen "
                "parkenden Wagen gefahren. Der Halter heißt Herr Lars Brandt, wir haben Daten ausgetauscht. "
                "Laut Werkstatt kostet die Reparatur an seinem Auto rund 12.500 €.\n\nMeine Haftpflicht läuft "
                "unter VS-201877.\n\nMit freundlichen Grüßen\nJonas Petersen\nTel. 0151 2233 4455"
            ),
            "classify": {"category": "liability", "confidence": "high", "reason": "Schaden an fremdem Fahrzeug"},
            "extract": {
                "summary": "Haftpflichtschaden: fremdes Auto beim Ausparken beschädigt, ca. 12.500 €",
                "fields": {
                    "claimant_name": v("Jonas Petersen", "Jonas Petersen"),
                    "claimant_email": v("jonas.petersen@example.net", "jonas.petersen@example.net", "medium"),
                    "claimant_phone": v("0151 2233 4455", "0151 2233 4455"),
                    "policy_number": v("VS-201877", "unter VS-201877"),
                    "incident_date": v("2026-12-17", "am 17.12.2026"),
                    "incident_location": v("Sophienhof, Kiel", "am Sophienhof in Kiel"),
                    "description": v("Beim Ausparken gegen einen parkenden Wagen gefahren.",
                                     "beim Ausparken am Sophienhof in Kiel gegen einen parkenden Wagen gefahren"),
                    "third_party": v("Lars Brandt", "Herr Lars Brandt"),
                    "claim_amount": v(12500, "rund 12.500 €"),
                },
            },
        },
        {
            "title": "Sturz auf Glatteis (Police fehlt)",
            "subject": "Unfall vor unserem Haus",
            "sender_name": "Ingrid Hansen",
            "sender_email": "ingrid.hansen@example.com",
            "text": (
                "Sehr geehrte Damen und Herren,\n\nmeine Mutter ist am 16.12.2026 auf dem vereisten Gehweg vor "
                "unserem Haus in der Holtenauer Straße 80 gestürzt und hat sich das Handgelenk gebrochen. Sie "
                "wurde am selben Tag im Städtischen Krankenhaus behandelt.\n\nDie Versicherungsnummer habe ich "
                "gerade nicht zur Hand. Bitte melden Sie sich, was Sie noch brauchen.\n\nIngrid Hansen"
            ),
            "classify": {"category": "medical", "confidence": "high", "reason": "Sturz mit Knochenbruch"},
            "extract": {
                "summary": "Personenschaden: Sturz auf Glatteis, Handgelenk gebrochen",
                "fields": {
                    "claimant_name": v("Ingrid Hansen", "Ingrid Hansen"),
                    "claimant_email": v("ingrid.hansen@example.com", "ingrid.hansen@example.com", "medium"),
                    "claimant_phone": NONE,
                    "policy_number": v(None, "Die Versicherungsnummer habe ich gerade nicht zur Hand"),
                    "incident_date": v("2026-12-16", "am 16.12.2026"),
                    "incident_location": v("Holtenauer Straße 80", "Holtenauer Straße 80"),
                    "description": v("Sturz auf vereistem Gehweg, Handgelenk gebrochen.",
                                     "auf dem vereisten Gehweg vor unserem Haus"),
                    "injury": v("Handgelenk gebrochen", "das Handgelenk gebrochen"),
                    "treatment_date": v("2026-12-16", "am selben Tag im Städtischen Krankenhaus behandelt", "medium"),
                },
            },
        },
        {
            "title": "Sturmschaden am Dach (Großschaden)",
            "subject": "Dach abgedeckt nach Sturm",
            "sender_name": "Hof Thomsen GbR",
            "sender_email": "info@hof-thomsen.example",
            "text": (
                "Moin,\n\nder Sturm in der Nacht zum 12.12.2026 hat auf unserem Hof in 24253 Probsteierhagen "
                "das halbe Scheunendach abgedeckt. Ein Dachdecker schätzt die Kosten auf etwa 65.000 Euro.\n\n"
                "Versicherungsschein VS-730041, Ansprechpartner ist Hauke Thomsen, 04348 9120.\n\nGruß"
            ),
            "classify": {"category": "damage", "confidence": "high", "reason": "Sturmschaden am Gebäude"},
            "extract": {
                "summary": "Sturmschaden: Scheunendach abgedeckt, ca. 65.000 Euro",
                "fields": {
                    "claimant_name": v("Hauke Thomsen", "Ansprechpartner ist Hauke Thomsen"),
                    "claimant_email": v("info@hof-thomsen.example", "info@hof-thomsen.example", "medium"),
                    "claimant_phone": v("04348 9120", "04348 9120"),
                    "policy_number": v("VS-730041", "Versicherungsschein VS-730041"),
                    "incident_date": v("2026-12-12", "in der Nacht zum 12.12.2026", "medium"),
                    "incident_location": v("24253 Probsteierhagen", "24253 Probsteierhagen"),
                    "description": v("Sturm hat das halbe Scheunendach abgedeckt.", "das halbe Scheunendach abgedeckt"),
                    "claim_amount": v(65000, "auf etwa 65.000 Euro"),
                    "damage_type": v("sturm", "der Sturm"),
                },
            },
        },
        {
            "title": "Adressänderung (keine Schadenmeldung)",
            "subject": "Neue Adresse",
            "sender_name": "Mehmet Kaya",
            "sender_email": "m.kaya@example.org",
            "text": (
                "Hallo,\n\nich bin umgezogen und wohne seit dem 1. Dezember in der Feldstraße 9, 24105 Kiel. "
                "Bitte ändern Sie die Adresse in meinem Vertrag VS-110254.\n\nDanke und Gruß\nMehmet Kaya"
            ),
            "classify": {"category": "other", "confidence": "high", "reason": "Adressänderung, kein Schaden"},
            "extract": {
                "summary": "Adressänderung zum Vertrag VS-110254",
                "fields": {
                    "claimant_name": v("Mehmet Kaya", "Mehmet Kaya"),
                    "claimant_email": v("m.kaya@example.org", "m.kaya@example.org", "medium"),
                    "claimant_phone": NONE,
                    "policy_number": v("VS-110254", "Vertrag VS-110254"),
                    "incident_date": NONE,
                    "incident_location": NONE,
                    "description": v("Umzug, neue Adresse Feldstraße 9, 24105 Kiel.", "Feldstraße 9, 24105 Kiel"),
                    "request_type": v("Adressänderung", "Bitte ändern Sie die Adresse"),
                },
            },
        },
    ],
    "kundenservice": [
        {
            "title": "Wo bleibt meine Sendung?",
            "subject": "Wo bleibt meine Sendung SN-884120?",
            "sender_name": "Petra Meier",
            "sender_email": "p.meier@example.com",
            "text": (
                "Guten Tag,\n\nich habe am 10.12. bestellt (Bestellnummer B-2026-48213), die Sendung SN-884120 "
                "ist aber immer noch nicht da. Können Sie mir sagen, wann sie kommt?\n\nViele Grüße\nPetra Meier"
            ),
            "classify": {"category": "shipment_status", "confidence": "high", "reason": "Frage nach Lieferstatus"},
            "extract": {
                "summary": "Sendungsstatus SN-884120 zu Bestellung B-2026-48213",
                "fields": {
                    "customer_name": v("Petra Meier", "Petra Meier"),
                    "customer_email": v("p.meier@example.com", "p.meier@example.com", "medium"),
                    "order_number": v("B-2026-48213", "Bestellnummer B-2026-48213"),
                    "tracking_number": v("SN-884120", "die Sendung SN-884120"),
                },
            },
        },
        {
            "title": "Kaffeemaschine defekt (Reklamation)",
            "subject": "Reklamation Bestellung B-2026-47790",
            "sender_name": "Tobias Lange",
            "sender_email": "tobias.lange@example.net",
            "text": (
                "Hallo,\n\ndie Kaffeemaschine Barista Pro aus meiner Bestellung B-2026-47790 ist nach drei "
                "Tagen ausgefallen. Das Display bleibt dunkel, sie macht keinen Mucks mehr. Ich hätte gern "
                "ein Ersatzgerät.\n\nGruß\nTobias Lange"
            ),
            "classify": {"category": "complaint", "confidence": "high", "reason": "Defektes Gerät, Ersatz gewünscht"},
            "extract": {
                "summary": "Reklamation: Kaffeemaschine Barista Pro nach drei Tagen defekt, Ersatz gewünscht",
                "fields": {
                    "customer_name": v("Tobias Lange", "Tobias Lange"),
                    "customer_email": v("tobias.lange@example.net", "tobias.lange@example.net", "medium"),
                    "order_number": v("B-2026-47790", "Bestellung B-2026-47790"),
                    "product": v("Kaffeemaschine Barista Pro", "die Kaffeemaschine Barista Pro"),
                    "issue": v("Nach drei Tagen ausgefallen, Display bleibt dunkel.", "Das Display bleibt dunkel"),
                    "desired_resolution": v("ersatz", "Ich hätte gern ein Ersatzgerät"),
                },
            },
        },
        {
            "title": "Rechnung als PDF",
            "subject": "Rechnung benötigt",
            "sender_name": "Clara Wendt",
            "sender_email": "clara.wendt@example.org",
            "text": (
                "Hallo zusammen,\n\nkönnten Sie mir die Rechnung zu Bestellung B-2026-46102 noch einmal als PDF "
                "schicken? Ich brauche sie für meine Steuer.\n\nDanke!\nClara Wendt"
            ),
            "classify": {"category": "question", "confidence": "high", "reason": "Bitte um Rechnungskopie"},
            "extract": {
                "summary": "Rechnungskopie als PDF zu Bestellung B-2026-46102",
                "fields": {
                    "customer_name": v("Clara Wendt", "Clara Wendt"),
                    "customer_email": v("clara.wendt@example.org", "clara.wendt@example.org", "medium"),
                    "order_number": v("B-2026-46102", "Bestellung B-2026-46102"),
                    "topic": v("Rechnungskopie als PDF", "die Rechnung zu Bestellung B-2026-46102 noch einmal als PDF"),
                },
            },
        },
        {
            "title": "Abo kündigen",
            "subject": "Kündigung",
            "sender_name": "Felix Brandt",
            "sender_email": "felix.brandt@example.com",
            "text": (
                "Hiermit kündige ich mein Kaffee-Abo mit der Nummer ABO-55210 zum 31.01.2027. Bitte bestätigen "
                "Sie mir die Kündigung schriftlich.\n\nFelix Brandt"
            ),
            "classify": {"category": "cancellation", "confidence": "high", "reason": "Ausdrückliche Kündigung"},
            "extract": {
                "summary": "Kündigung Kaffee-Abo ABO-55210 zum 31.01.2027",
                "fields": {
                    "customer_name": v("Felix Brandt", "Felix Brandt"),
                    "customer_email": v("felix.brandt@example.com", "felix.brandt@example.com", "medium"),
                    "order_number": NONE,
                    "contract_number": v("ABO-55210", "mit der Nummer ABO-55210"),
                    "cancellation_date": v("2027-01-31", "zum 31.01.2027"),
                },
            },
        },
        {
            "title": "Paket fehlt (ohne Sendungsnummer)",
            "subject": "Paket nicht angekommen",
            "sender_name": "Anna Schulz",
            "sender_email": "anna.schulz@example.net",
            "text": (
                "Hallo, mein Paket ist nach über einer Woche immer noch nicht da. Ich habe die Sendungsnummer "
                "leider nicht mehr. Bestellt habe ich auf den Namen Anna Schulz. Was kann ich tun?"
            ),
            "classify": {"category": "shipment_status", "confidence": "medium", "reason": "Paket fehlt, kaum Angaben"},
            "extract": {
                "summary": "Paket seit über einer Woche nicht angekommen, keine Sendungsnummer",
                "fields": {
                    "customer_name": v("Anna Schulz", "auf den Namen Anna Schulz"),
                    "customer_email": v("anna.schulz@example.net", "anna.schulz@example.net", "medium"),
                    "order_number": NONE,
                    "tracking_number": v(None, "Ich habe die Sendungsnummer leider nicht mehr"),
                },
            },
        },
    ],
    "bestellung-erp": [
        {
            "title": "Bestellung mit drei Positionen",
            "subject": "Bestellung KW 52",
            "sender_name": "Nordbau GmbH, Einkauf",
            "sender_email": "einkauf@nordbau.example",
            "text": (
                "Guten Morgen,\n\nbitte liefern Sie uns bis zum 23.12.2026 an unser Lager in der Werftstraße 4, "
                "24143 Kiel:\n\n- 40 Stk AX-200 Montageschiene 2 m\n- 12 Karton SR-16 Schraubenset\n"
                "- 3 Palette ZM-25 Zementmörtel\n\nUnser Bestellzeichen: NB-7781. Kundennummer K-20451.\n\n"
                "Danke und Gruß\nMarta Nowak\nEinkauf Nordbau GmbH"
            ),
            "classify": {"category": "order", "confidence": "high", "reason": "Bestellung mit Positionen"},
            "extract": {
                "summary": "Bestellung NB-7781: 3 Positionen, Lieferung bis 23.12.2026",
                "fields": {
                    "customer_number": v("K-20451", "Kundennummer K-20451"),
                    "company": v("Nordbau GmbH", "Einkauf Nordbau GmbH"),
                    "contact_name": v("Marta Nowak", "Marta Nowak"),
                    "contact_email": v("einkauf@nordbau.example", "einkauf@nordbau.example", "medium"),
                    "order_reference": v("NB-7781", "Unser Bestellzeichen: NB-7781"),
                    "delivery_date": v("2026-12-23", "bis zum 23.12.2026"),
                    "delivery_address": v("Werftstraße 4, 24143 Kiel", "Werftstraße 4, 24143 Kiel"),
                    "positions": v(
                        [
                            {"article_number": "AX-200", "description": "Montageschiene 2 m", "quantity": 40, "unit": "stk"},
                            {"article_number": "SR-16", "description": "Schraubenset", "quantity": 12, "unit": "karton"},
                            {"article_number": "ZM-25", "description": "Zementmörtel", "quantity": 3, "unit": "palette"},
                        ],
                        "- 40 Stk AX-200 Montageschiene 2 m",
                    ),
                },
            },
        },
        {
            "title": "Unklare Menge (zur Prüfung)",
            "subject": "Nachbestellung",
            "sender_name": "Holzwerk Rasmussen",
            "sender_email": "bestellung@holzwerk-rasmussen.example",
            "text": (
                "Hallo,\n\nwir brauchen wieder ein paar Kartons von den Holzdübeln HD-8, so wie letztes Mal, "
                "und 200 Stk Winkelverbinder WV-90.\n\nKundennr. K-31877\n\nGruß\nPer Rasmussen"
            ),
            "classify": {"category": "order", "confidence": "high", "reason": "Nachbestellung"},
            "extract": {
                "summary": "Nachbestellung Holzdübel HD-8 und Winkelverbinder WV-90",
                "fields": {
                    "customer_number": v("K-31877", "Kundennr. K-31877"),
                    "company": v("Holzwerk Rasmussen", None, "medium"),
                    "contact_name": v("Per Rasmussen", "Per Rasmussen"),
                    "contact_email": v("bestellung@holzwerk-rasmussen.example", "bestellung@holzwerk-rasmussen.example",
                                       "medium"),
                    "order_reference": NONE,
                    "delivery_date": NONE,
                    "delivery_address": NONE,
                    "positions": v(
                        [
                            {"article_number": "HD-8", "description": "Holzdübel", "quantity": None, "unit": "karton"},
                            {"article_number": "WV-90", "description": "Winkelverbinder", "quantity": 200, "unit": "stk"},
                        ],
                        "ein paar Kartons von den Holzdübeln HD-8",
                        "low",
                    ),
                },
            },
        },
        {
            "title": "Liefertermin ändern",
            "subject": "Änderung Bestellung NB-7702",
            "sender_name": "Nordbau GmbH, Einkauf",
            "sender_email": "einkauf@nordbau.example",
            "text": (
                "Hallo,\n\nbei unserer Bestellung NB-7702 (Kundennummer K-20451) muss der Liefertermin bitte "
                "auf den 08.01.2027 verschoben werden, die Baustelle ist vorher nicht frei.\n\nGruß\nMarta Nowak"
            ),
            "classify": {"category": "order_change", "confidence": "high", "reason": "Terminänderung"},
            "extract": {
                "summary": "Bestellung NB-7702: Liefertermin auf 08.01.2027 verschieben",
                "fields": {
                    "customer_number": v("K-20451", "Kundennummer K-20451"),
                    "company": v("Nordbau GmbH", None, "medium"),
                    "contact_name": v("Marta Nowak", "Marta Nowak"),
                    "contact_email": v("einkauf@nordbau.example", "einkauf@nordbau.example", "medium"),
                    "order_reference": v("NB-7702", "bei unserer Bestellung NB-7702"),
                    "change_description": v("Liefertermin auf 08.01.2027 verschieben",
                                            "auf den 08.01.2027 verschoben werden"),
                },
            },
        },
        {
            "title": "Angebotsanfrage (ins CRM)",
            "subject": "Anfrage Edelstahlgeländer",
            "sender_name": "Lena Vogt",
            "sender_email": "l.vogt@vogt-metall.example",
            "text": (
                "Guten Tag,\n\nwir planen ein Projekt mit ca. 120 m Edelstahlgeländer. Können Sie uns ein "
                "Angebot für Handlauf GL-42 inklusive Halterungen machen? Wir sind Kunde unter K-40112.\n\n"
                "Freundliche Grüße\nLena Vogt\nVogt Metallbau"
            ),
            "classify": {"category": "inquiry", "confidence": "high", "reason": "Bitte um Angebot"},
            "extract": {
                "summary": "Angebotsanfrage: ca. 120 m Handlauf GL-42 mit Halterungen",
                "fields": {
                    "customer_number": v("K-40112", "Kunde unter K-40112"),
                    "company": v("Vogt Metallbau", "Vogt Metallbau"),
                    "contact_name": v("Lena Vogt", "Lena Vogt"),
                    "contact_email": v("l.vogt@vogt-metall.example", "l.vogt@vogt-metall.example", "medium"),
                    "requested_items": v("ca. 120 m Handlauf GL-42 inklusive Halterungen",
                                         "Handlauf GL-42 inklusive Halterungen"),
                },
            },
        },
        {
            "title": "Bestellung ohne Kundennummer",
            "subject": "Bestellung",
            "sender_name": "Café Hafenblick",
            "sender_email": "kontakt@cafe-hafenblick.example",
            "text": (
                "Hallo, wir möchten 6 Karton Pappbecher PB-300 und 2 Karton Deckel DK-300 bestellen. "
                "Lieferung bitte an Café Hafenblick, Kiellinie 21, 24105 Kiel. Danke, Jana"
            ),
            "classify": {"category": "order", "confidence": "high", "reason": "Bestellung mit Positionen"},
            "extract": {
                "summary": "Bestellung Pappbecher und Deckel für Café Hafenblick",
                "fields": {
                    "customer_number": NONE,
                    "company": v("Café Hafenblick", "an Café Hafenblick"),
                    "contact_name": v("Jana", "Danke, Jana", "medium"),
                    "contact_email": v("kontakt@cafe-hafenblick.example", "kontakt@cafe-hafenblick.example", "medium"),
                    "order_reference": NONE,
                    "delivery_date": NONE,
                    "delivery_address": v("Kiellinie 21, 24105 Kiel", "Kiellinie 21, 24105 Kiel"),
                    "positions": v(
                        [
                            {"article_number": "PB-300", "description": "Pappbecher", "quantity": 6, "unit": "karton"},
                            {"article_number": "DK-300", "description": "Deckel", "quantity": 2, "unit": "karton"},
                        ],
                        "6 Karton Pappbecher PB-300 und 2 Karton Deckel DK-300",
                    ),
                },
            },
        },
    ],
}


def sample_recordings() -> dict[str, dict[str, Any]]:
    """Liefert die Aufnahmen im Format des Mock-Providers (Schlüssel siehe recording_key)."""
    from ..llm.providers.mock import recording_key

    result: dict[str, dict[str, Any]] = {}
    for samples in SAMPLES.values():
        for sample in samples:
            result[recording_key("classify", sample["text"])] = sample["classify"]
            category = sample["classify"]["category"]
            result[recording_key("extract", sample["text"], category)] = sample["extract"]
    return result


def public_samples(slug: str) -> list[dict[str, Any]]:
    return [
        {k: s[k] for k in ("title", "subject", "sender_name", "sender_email", "text")}
        for s in SAMPLES.get(slug, [])
    ]


__all__ = ["SAMPLES", "public_samples", "sample_recordings"]
