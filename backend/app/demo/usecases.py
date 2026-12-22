"""Die drei Demo-Use-Cases. Konnektor-IDs werden beim Seed über die Namen eingesetzt."""
from __future__ import annotations

from typing import Any


def _f(name: str, label: str, ftype: str = "string", required: bool = False, description: str = "", **extra: Any) -> dict:
    return {"name": name, "label": label, "type": ftype, "required": required, "description": description, **extra}


def _rule(priority: str, *conds: tuple[str, str, Any], note: str = "") -> dict:
    return {"priority": priority, "when": [{"field": f, "op": op, "value": v} for f, op, v in conds], "note": note}


INSURANCE: dict[str, Any] = {
    "name": "Versicherung · Schadenmeldung",
    "slug": "versicherung-schaden",
    "description": "Schadenmeldungen erkennen, auslesen und im Schadensystem anlegen.",
    "connectors": {"damage": ["Schadensystem"], "medical": ["Schadensystem"], "liability": ["Schadensystem"],
                   "other": ["Schadensystem"]},
    "config": {
        "language": "de",
        "domain": "Sachversicherung, Schadenbearbeitung",
        "prompt_hints": "Versicherungsscheinnummern haben das Format VS-123456. Beträge sind in Euro.",
        "review_threshold": 0.8,
        "fallback_category": "other",
        "common_fields": [
            _f("claimant_name", "Name des Versicherungsnehmers", required=True),
            _f("claimant_email", "E-Mail", "email"),
            _f("claimant_phone", "Telefon", "phone"),
            _f("policy_number", "Versicherungsscheinnummer", required=True, description="Format VS-123456"),
            _f("incident_date", "Schadendatum", "date", required=True),
            _f("incident_location", "Schadenort"),
            _f("description", "Schadenbeschreibung", "text", description="Was ist passiert, in 1 bis 3 Sätzen"),
        ],
        "categories": [
            {"key": "damage", "label": "Sachschaden", "description": "Schäden an Gebäude, Hausrat oder Fahrzeug",
             "keywords": ["Wasserschaden", "Sturm", "Einbruch", "Brand", "Rohrbruch"],
             "fields": [_f("claim_amount", "Geschätzte Schadenhöhe", "number"),
                        _f("damage_type", "Schadenart", "enum",
                           enum_values=["wasser", "feuer", "sturm", "einbruch", "kfz", "sonstiges"])],
             "default_priority": "high"},
            {"key": "medical", "label": "Personenschaden", "description": "Verletzungen, Unfälle mit Personenschaden",
             "keywords": ["verletzt", "Krankenhaus", "Unfall", "Arzt"],
             "fields": [_f("injury", "Verletzung", "text"), _f("treatment_date", "Behandlungsdatum", "date")],
             "default_priority": "urgent"},
            {"key": "liability", "label": "Haftpflicht", "description": "Der Kunde hat einem Dritten Schaden zugefügt",
             "keywords": ["beschädigt", "Nachbar", "fremdes Auto", "Schuld"],
             "fields": [_f("third_party", "Geschädigter Dritter"), _f("claim_amount", "Geschätzte Schadenhöhe", "number")],
             "default_priority": "high"},
            {"key": "other", "label": "Sonstiges", "description": "Keine Schadenmeldung, z. B. Vertragsfrage",
             "fields": [_f("request_type", "Art des Anliegens")], "auto_deliver": False, "default_priority": "low"},
        ],
        "priority_rules": [
            _rule("urgent", ("claim_amount", "gte", 50000), note="Großschaden"),
            _rule("high", ("claim_amount", "gte", 10000)),
            _rule("low", ("claim_amount", "lt", 3000), ("category", "not_in", ["medical", "liability", "damage"])),
        ],
        "default_mapping": {
            "title": "{{ summary }}",
            "claim_type": "{{ category }}",
            "priority": "{{ priority }}",
            "policy_number": "{{ fields.policy_number }}",
            "claimant": {"name": "{{ fields.claimant_name }}", "email": "{{ fields.claimant_email }}",
                         "phone": "{{ fields.claimant_phone }}"},
            "incident": {"date": "{{ fields.incident_date }}", "location": "{{ fields.incident_location }}",
                         "description": "{{ fields.description }}"},
            "amount": "{{ fields.claim_amount }}",
            "damage_type": "{{ fields.damage_type }}",
            "injury": "{{ fields.injury }}",
            "third_party": "{{ fields.third_party }}",
            "missing": "{{ missing_fields }}",
            "inbound": {"job_id": "{{ job.id }}", "confidence": "{{ confidence }}"},
        },
        "sender_name": "Schadenservice",
    },
}

CUSTOMER_SERVICE: dict[str, Any] = {
    "name": "Kundenservice",
    "slug": "kundenservice",
    "description": "Anfragen im Onlinehandel vorsortieren und im Ticketsystem anlegen.",
    "connectors": {"shipment_status": ["Ticketsystem"], "complaint": ["Ticketsystem"], "question": ["Ticketsystem"],
                   "cancellation": ["Ticketsystem"], "other": ["Ticketsystem"]},
    "config": {
        "language": "de",
        "domain": "Onlinehandel, Kundenservice",
        "prompt_hints": "Bestellnummern haben das Format B-2026-12345, Sendungsnummern beginnen mit SN.",
        "review_threshold": 0.8,
        "fallback_category": "other",
        "common_fields": [
            _f("customer_name", "Kundenname"),
            _f("customer_email", "E-Mail", "email"),
            _f("order_number", "Bestellnummer", description="Format B-2026-12345"),
        ],
        "categories": [
            {"key": "shipment_status", "label": "Sendungsstatus", "description": "Frage, wo eine Lieferung bleibt",
             "keywords": ["Sendung", "Lieferung", "Paket", "wo bleibt"],
             "fields": [_f("tracking_number", "Sendungsnummer", required=True, description="beginnt mit SN")],
             "default_priority": "low"},
            {"key": "complaint", "label": "Reklamation", "description": "Ware defekt, falsch oder unvollständig",
             "keywords": ["defekt", "kaputt", "falsch geliefert", "Reklamation"],
             "fields": [_f("product", "Produkt", required=True), _f("issue", "Problem", "text", required=True),
                        _f("desired_resolution", "Gewünschte Lösung", "enum",
                           enum_values=["ersatz", "erstattung", "reparatur", "gutschrift", "unklar"])],
             "always_review": True, "default_priority": "high"},
            {"key": "question", "label": "Rückfrage", "description": "Allgemeine Frage zu Bestellung, Rechnung, Konto",
             "fields": [_f("topic", "Thema", required=True)], "default_priority": "medium"},
            {"key": "cancellation", "label": "Kündigung", "description": "Kündigung eines Abos oder Vertrags",
             "keywords": ["kündigen", "Kündigung", "Abo beenden"],
             "fields": [_f("contract_number", "Vertrags- oder Abonummer"),
                        _f("cancellation_date", "Gewünschtes Kündigungsdatum", "date")],
             "always_review": True, "default_priority": "high"},
            {"key": "other", "label": "Sonstiges", "description": "Passt zu keiner anderen Kategorie",
             "auto_deliver": False, "default_priority": "low"},
        ],
        "default_mapping": {
            "subject": "{{ summary }}",
            "queue": "{{ {'shipment_status': 'Versand', 'complaint': 'Reklamation', 'question': 'Support', "
                     "'cancellation': 'Vertrag'}.get(category, 'Support') }}",
            "type": "{{ category_label }}",
            "priority": "{{ priority }}",
            "requester": {"name": "{{ fields.customer_name or email.sender_name }}",
                          "email": "{{ fields.customer_email or email.sender_email }}"},
            "order_number": "{{ fields.order_number }}",
            "custom_fields": "{{ fields }}",
            "inbound_job_id": "{{ job.id }}",
        },
        "sender_name": "Kundenservice",
    },
}

ORDERS: dict[str, Any] = {
    "name": "Bestellung ins ERP",
    "slug": "bestellung-erp",
    "description": "Bestellungen mit Positionen auslesen und als Auftrag im ERP anlegen.",
    "connectors": {"order": ["ERP"], "order_change": ["ERP"], "inquiry": ["CRM"]},
    "config": {
        "language": "de",
        "domain": "Großhandel, Auftragserfassung",
        "prompt_hints": "Kundennummern haben das Format K-12345. Artikelnummern sind alphanumerisch, z. B. AX-200.",
        "review_threshold": 0.8,
        "common_fields": [
            _f("customer_number", "Kundennummer", required=True, description="Format K-12345"),
            _f("company", "Firma"),
            _f("contact_name", "Ansprechpartner"),
            _f("contact_email", "E-Mail", "email"),
        ],
        "categories": [
            {"key": "order", "label": "Bestellung", "description": "Neue Bestellung mit Artikeln und Mengen",
             "keywords": ["bestellen", "Bestellung", "liefern Sie"],
             "fields": [
                 _f("order_reference", "Bestellzeichen des Kunden"),
                 _f("delivery_date", "Wunschliefertermin", "date"),
                 _f("delivery_address", "Lieferadresse", "text"),
                 _f("positions", "Positionen", "list", required=True, item_fields=[
                     {"name": "article_number", "type": "string", "description": "Artikelnummer"},
                     {"name": "description", "type": "string", "description": "Bezeichnung"},
                     {"name": "quantity", "type": "number", "description": "Menge"},
                     {"name": "unit", "type": "enum", "enum_values": ["stk", "kg", "m", "l", "karton", "palette"]},
                 ]),
             ]},
            {"key": "order_change", "label": "Bestelländerung", "description": "Änderung oder Storno einer Bestellung",
             "fields": [_f("order_reference", "Betroffene Bestellung", required=True),
                        _f("change_description", "Gewünschte Änderung", "text", required=True)],
             "auto_deliver": False, "default_priority": "high"},
            {"key": "inquiry", "label": "Angebotsanfrage", "description": "Anfrage nach Preis oder Verfügbarkeit",
             "fields": [_f("requested_items", "Angefragte Artikel", "text", required=True)],
             "mapping": {"lead_source": "E-Mail", "company": "{{ fields.company }}",
                         "contact": "{{ fields.contact_name }}", "email": "{{ fields.contact_email }}",
                         "customer_number": "{{ fields.customer_number }}", "interest": "{{ fields.requested_items }}",
                         "task": "Angebot erstellen: {{ summary }}"}},
        ],
        "default_mapping": {
            "customer_no": "{{ fields.customer_number }}",
            "external_ref": "{{ fields.order_reference }}",
            "requested_delivery": "{{ fields.delivery_date }}",
            "ship_to": "{{ fields.delivery_address }}",
            "lines": "{{ fields.positions }}",
            "change": "{{ fields.change_description }}",
            "type": "{{ category }}",
            "priority": "{{ priority }}",
            "contact": {"name": "{{ fields.contact_name }}", "email": "{{ fields.contact_email }}"},
            "note": "{{ summary }}",
        },
        "sender_name": "Auftragsannahme",
    },
}

DEMO_USE_CASES = [INSURANCE, CUSTOMER_SERVICE, ORDERS]

DEMO_CONNECTORS = [
    {"name": "Schadensystem", "type": "demo", "config": {"collection": "schaeden"}},
    {"name": "Ticketsystem", "type": "demo", "config": {"collection": "tickets"}},
    {"name": "ERP", "type": "demo", "config": {"collection": "auftraege"}},
    {"name": "CRM", "type": "demo", "config": {"collection": "crm_leads"}},
]


def with_connector_ids(spec: dict[str, Any], ids_by_name: dict[str, int]) -> dict[str, Any]:
    import copy

    config = copy.deepcopy(spec["config"])
    for cat in config["categories"]:
        cat["connector_ids"] = [ids_by_name[n] for n in spec["connectors"].get(cat["key"], []) if n in ids_by_name]
    return config


__all__ = ["DEMO_CONNECTORS", "DEMO_USE_CASES", "with_connector_ids"]
