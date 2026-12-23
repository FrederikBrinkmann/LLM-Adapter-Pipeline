"""Vorlagen je Anwendungsfall und Sprache. Jede Vorlage ist eine eigene Vorlagenfamilie.

Der Split hält Familien zusammen (split.py): Vorlagen im Testset kommen in Training und Dev nicht vor.
Platzhalter siehe generate.py (_slots_*). ``[[ ... ]]`` = Abschnitt entfällt, wenn ein Wert fehlt.
"""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Template:
    family: str
    use_case: str
    lang: str
    subject: str
    body: str


T = Template
TEMPLATES: tuple[Template, ...] = (
    # --- Schadenmeldung -----------------------------------------------------------------------------
    T("schaden_de_1", "schadenmeldung", "de", "Schadenmeldung[[ {policy_number}]]",
      "ich möchte einen Schaden melden: {damage_desc}[[, und zwar am {incident_date}]].[[ Schadenort ist {incident_location}.]]"
      "[[ Ein Handwerker schätzt die Kosten auf etwa {claim_amount}.]]\n\n[[Meine Versicherungsnummer lautet {policy_number}.]]"),
    T("schaden_de_2", "schadenmeldung", "de", "Neuer Schaden",
      "leider muss ich Ihnen einen Schaden melden: {damage_desc}.[[ Das ist am {incident_date} passiert.]][[ Ort: {incident_location}.]]\n\n"
      "[[Vertrag: {policy_number}\n]][[Geschätzter Schaden: {claim_amount}\n]][[Kennzeichen meines Fahrzeugs: {license_plate}\n]]"
      "Bitte teilen Sie mir mit, welche Unterlagen Sie noch benötigen."),
    T("schaden_de_3", "schadenmeldung", "de", "Bitte um Rückruf wegen Schaden",
      "kurze Info vorab: {damage_desc}. [[Passiert ist das am {incident_date}. ]][[Adresse: {incident_location}. ]]"
      "[[Unser Fahrzeug ({license_plate}) ist betroffen. ]][[Die Reparatur wird wohl rund {claim_amount} kosten. ]]"
      "\n[[Police {policy_number}. ]]Fotos schicke ich gern nach."),
    T("schaden_de_4", "schadenmeldung", "de", "Schaden[[ zu Vertrag {policy_number}]]",
      "hiermit zeige ich folgenden Schadenfall an:\n\n[[Versicherungsschein: {policy_number}\n]][[Schadentag: {incident_date}\n]]"
      "[[Schadenort: {incident_location}\n]][[Kfz-Kennzeichen: {license_plate}\n]][[Schadenhöhe (geschätzt): {claim_amount}\n]]"
      "Hergang: {damage_desc}.\n\nIch bitte um schnelle Bearbeitung."),
    T("schaden_de_5", "schadenmeldung", "de", "Wasser, Sturm oder was auch immer - Hilfe",
      "ich weiß gar nicht wo ich anfangen soll. {damage_desc_cap}[[, und zwar am {incident_date}]]. "
      "[[Es geht um {incident_location}. ]][[Mein Mann meint, das kostet bestimmt {claim_amount}. ]]"
      "[[Die Nummer von unserem Vertrag ist {policy_number}, glaube ich.]] Was muss ich jetzt tun?"),
    T("schaden_en_1", "schadenmeldung", "en", "Claim notification[[ {policy_number}]]",
      "I would like to report a claim. On {incident_date} {damage_desc}.[[ Location: {incident_location}.]]"
      "[[ The estimated cost is {claim_amount}.]][[ My policy number is {policy_number}.]]"
      "[[ Vehicle registration: {license_plate}.]]"),
    T("schaden_en_2", "schadenmeldung", "en", "Damage report",
      "please find below the details of a loss:\n[[Policy: {policy_number}\n]][[Date of loss: {incident_date}\n]]"
      "[[Place: {incident_location}\n]][[Estimate: {claim_amount}\n]]Description: {damage_desc}."),
    T("schaden_en_3", "schadenmeldung", "en", "Urgent - damage",
      "{damage_desc_cap}[[ ({incident_date})]]. [[We are insured with you under {policy_number}. ]]"
      "[[Repair quote is around {claim_amount}. ]]Please call me back."),

    # --- Bestellung / Catering ----------------------------------------------------------------------
    T("bestellung_de_1", "bestellung", "de", "Catering-Anfrage[[ für den {event_date}]]",
      "wir feiern[[ am {event_date}]] {occasion} und möchten bei Ihnen bestellen: {order_items}."
      "[[ Wir sind {guest_count} Personen.]][[ Lieferung bitte um {event_time}.]][[ Lieferadresse: {delivery_address}.]]"
      "[[ Unser Budget liegt bei ungefähr {total_budget}.]]"),
    T("bestellung_de_2", "bestellung", "de", "Bestellung",
      "ich hätte gern folgende Bestellung aufgegeben:\n\n{order_items}\n\n[[Abholung/Lieferung: {event_date}]][[, {event_time}]]\n"
      "[[Lieferadresse: {delivery_address}\n]][[Personenzahl: {guest_count}\n]]\nVielen Dank im Voraus!"),
    T("bestellung_de_3", "bestellung", "de", "Frage wegen Torten und Brötchen",
      "für {occasion} bräuchten wir {order_items}. [[Das Ganze für ca. {guest_count} Gäste. ]]"
      "[[Geht das zum {event_date}]][[ gegen {event_time}]]? [[Max. {total_budget}, mehr ist leider nicht drin. ]]"
      "[[Bitte liefern an: {delivery_address}]]"),
    T("bestellung_de_4", "bestellung", "de", "Auftrag Bewirtung[[ {event_date}]]",
      "wie telefonisch besprochen bestellen wir verbindlich für {occasion}:\n- {order_items}\n"
      "[[Termin: {event_date}]][[ um {event_time}]]\n[[Teilnehmer: {guest_count}\n]][[Ort: {delivery_address}\n]]"
      "[[Kostenrahmen: {total_budget}\n]]Rechnung bitte an die Firmenadresse."),
    T("bestellung_de_5", "bestellung", "de", "Kuchen fürs Büro",
      "könnt ihr uns [[am {event_date} ]]{order_items} vorbeibringen? [[So {event_time} wäre super. ]]"
      "[[Wir sind {guest_count} Leute. ]][[Adresse: {delivery_address}.]]"),
    T("bestellung_en_1", "bestellung", "en", "Catering request",
      "we are planning {occasion}[[ on {event_date}]] and would like to order {order_items}."
      "[[ There will be {guest_count} guests.]][[ Please deliver at {event_time}.]][[ Delivery address: {delivery_address}.]]"
      "[[ Our budget is about {total_budget}.]]"),
    T("bestellung_en_2", "bestellung", "en", "Order for the office",
      "Could you deliver {order_items}[[ on {event_date}]][[ around {event_time}]]? [[We are {guest_count} people. ]]"
      "[[Address: {delivery_address}.]]"),
    T("bestellung_en_3", "bestellung", "en", "Booking",
      "Order details:\n- Items: {order_items}\n[[- Date: {event_date}\n]][[- Time: {event_time}\n]][[- Guests: {guest_count}\n]]"
      "[[- Delivery: {delivery_address}\n]][[- Budget: {total_budget}\n]]"),

    # --- Eingangsrechnung ---------------------------------------------------------------------------
    T("rechnung_de_1", "eingangsrechnung", "de", "Rechnung {invoice_number}",
      "anbei erhalten Sie unsere Rechnung {invoice_number}[[ vom {invoice_date}]] für {service}.\n\n"
      "[[Nettobetrag: {net_amount}\n]][[zzgl. {vat_rate} USt: {vat_amount}\n]]Gesamtbetrag: {gross_amount}\n\n"
      "[[Bitte überweisen Sie den Betrag bis zum {due_date}.]][[ Konto: {iban}]][[ (BIC {bic})]]"
      "\n[[USt-IdNr.: {vat_id}]]"),
    T("rechnung_de_2", "eingangsrechnung", "de", "Ihre Rechnung von {supplier_name}",
      "vielen Dank für Ihren Auftrag. Für {service} berechnen wir Ihnen {gross_amount}"
      "[[ (netto {net_amount})]][[ inkl. MwSt. {vat_amount}]]. [[Rechnungsnummer: {invoice_number}. ]]"
      "[[Rechnungsdatum: {invoice_date}. ]][[Zahlbar bis {due_date}. ]]\n\n[[Bankverbindung: {bank_name}, IBAN {iban}]][[, BIC {bic}]]"),
    T("rechnung_de_3", "eingangsrechnung", "de", "RE {invoice_number}[[ / fällig {due_date}]]",
      "Rechnungs-Nr.: {invoice_number}\n[[Datum: {invoice_date}\n]][[Leistung: {service}\n]]\n"
      "[[Netto: {net_amount}\n]][[USt {vat_rate}: {vat_amount}\n]]Brutto: {gross_amount}\n\n[[Fällig am: {due_date}\n]]"
      "[[IBAN: {iban}\n]][[BIC: {bic}\n]][[Steuer-ID/USt-IdNr: {vat_id}]]"),
    T("rechnung_de_4", "eingangsrechnung", "de", "Zahlungserinnerung zur Rechnung {invoice_number}",
      "leider konnten wir zu unserer Rechnung {invoice_number}[[ vom {invoice_date}]] noch keinen Zahlungseingang feststellen. "
      "Offen ist ein Betrag von {gross_amount}. [[Wir bitten um Ausgleich bis spätestens {due_date}. ]]"
      "[[Unsere IBAN lautet {iban}. ]]Sollte sich Ihre Zahlung mit diesem Schreiben überschnitten haben, betrachten Sie es bitte als gegenstandslos."),
    T("rechnung_de_5", "eingangsrechnung", "de", "Rechnung[[ {invoice_number}]]",
      "hallo, hier die rechnung für {service}[[ (nr {invoice_number})]]. macht {gross_amount}[[ inkl. {vat_amount} mwst]]"
      "[[, netto also {net_amount}]]. [[bitte bis {due_date} ]][[an {iban} ]]überweisen, danke!"),
    T("rechnung_en_1", "eingangsrechnung", "en", "Invoice {invoice_number}",
      "please find attached invoice {invoice_number}[[ dated {invoice_date}]] for {service}.\n\n"
      "[[Net amount: {net_amount}\n]][[VAT ({vat_rate}): {vat_amount}\n]]Total due: {gross_amount}\n"
      "[[Payment due by {due_date}.\n]][[IBAN: {iban}\n]][[BIC/SWIFT: {bic}\n]][[VAT ID: {vat_id}]]"),
    T("rechnung_en_2", "eingangsrechnung", "en", "Payment request",
      "This is a friendly reminder that invoice {invoice_number}[[ issued on {invoice_date}]] over {gross_amount} "
      "[[is due on {due_date}]]. [[Please transfer to {iban}.]][[ BIC: {bic}.]]"),
    T("rechnung_en_3", "eingangsrechnung", "en", "Your invoice from {supplier_name}",
      "Invoice no. {invoice_number}\n[[Date: {invoice_date}\n]]Services: {service}\n[[Subtotal: {net_amount}\n]]"
      "[[Tax: {vat_amount}\n]]Total: {gross_amount}\n[[Due date: {due_date}\n]][[Bank account (IBAN): {iban}\n]]"),

    # --- Bankdaten-Änderung -------------------------------------------------------------------------
    T("bank_de_1", "bankdaten_aenderung", "de", "Neue Bankverbindung",
      "bitte ändern Sie meine Bankverbindung[[ ab dem {valid_from}]]. Die neue IBAN lautet {iban}"
      "[[, BIC {bic}]][[ ({bank_name})]].[[ Kontoinhaber: {account_holder}.]]\n[[Die alte IBAN {old_iban} bitte nicht mehr verwenden.]]"),
    T("bank_de_2", "bankdaten_aenderung", "de", "Änderung Lastschrift",
      "ich habe die Bank gewechselt. [[Ab {valid_from} ]]bitte die Beiträge von folgendem Konto abbuchen:\n\n"
      "[[Kontoinhaber: {account_holder}\n]]IBAN: {iban}\n[[BIC: {bic}\n]][[Bank: {bank_name}\n]]"),
    T("bank_de_3", "bankdaten_aenderung", "de", "Wichtig: Kontoänderung",
      "wir teilen Ihnen mit, dass sich unsere Bankverbindung geändert hat. Zahlungen leisten Sie bitte "
      "[[ab sofort bzw. ab {valid_from} ]]ausschließlich auf das Konto {iban}[[ bei der {bank_name}]][[, BIC {bic}]]."
      "[[ Kontoinhaber ist {account_holder}.]]"),
    T("bank_de_4", "bankdaten_aenderung", "de", "IBAN geändert",
      "kurze Info, meine neue IBAN ist {iban}[[ ({bank_name})]]. [[Gilt ab {valid_from}. ]][[Inhaber: {account_holder}]]"),
    T("bank_de_5", "bankdaten_aenderung", "de", "SEPA-Mandat neu",
      "für das SEPA-Lastschriftmandat gilt[[ ab dem {valid_from}]] die folgende Bankverbindung:\n"
      "[[{account_holder}\n]][[{bank_name}\n]]{iban}\n[[{bic}\n]][[Bisher: {old_iban}]]"),
    T("bank_en_1", "bankdaten_aenderung", "en", "Change of bank details",
      "please note our new bank details[[ effective {valid_from}]]: IBAN {iban}[[, BIC {bic}]][[, {bank_name}]]."
      "[[ Account holder: {account_holder}.]]"),
    T("bank_en_2", "bankdaten_aenderung", "en", "Updated payment information",
      "Kindly update your records. [[From {valid_from} ]]all payments should go to:\n[[Beneficiary: {account_holder}\n]]"
      "IBAN: {iban}\n[[SWIFT: {bic}\n]][[Bank: {bank_name}]]"),
    T("bank_en_3", "bankdaten_aenderung", "en", "New account",
      "my new IBAN is {iban}[[ at {bank_name}]]. [[Please use it from {valid_from}. ]][[Old one ({old_iban}) is closed.]]"),

    # --- Adressänderung -----------------------------------------------------------------------------
    T("adresse_de_1", "adressaenderung", "de", "Adressänderung",
      "ich bin umgezogen. [[Ab dem {valid_from} ]]lautet meine neue Anschrift:\n\n{new_street}\n{new_postal_code} {new_city}\n\n"
      "[[Meine alte Adresse war {old_address}. ]][[Zur Zuordnung: Geburtsdatum {birth_date}.]]"),
    T("adresse_de_2", "adressaenderung", "de", "Neue Adresse",
      "bitte ändern Sie meine Adresse in {new_street}, {new_postal_code} {new_city}[[ (gültig ab {valid_from})]]."
      "[[ Ich bin am {birth_date} geboren, falls Sie das zur Prüfung brauchen.]]"),
    T("adresse_de_3", "adressaenderung", "de", "Umzug",
      "wir ziehen um! [[Zum {valid_from} ]]sind wir unter folgender Adresse erreichbar: {new_street} in {new_postal_code} {new_city}. "
      "[[Bisher: {old_address}.]]"),
    T("adresse_de_4", "adressaenderung", "de", "Änderung der Anschrift",
      "Alte Anschrift: [[{old_address}]]\nNeue Anschrift: {new_street}, {new_postal_code} {new_city}\n[[Gültig ab: {valid_from}\n]]"
      "[[Geburtsdatum: {birth_date}\n]]"),
    T("adresse_de_5", "adressaenderung", "de", "Wohnort geändert",
      "seit [[dem {valid_from} ]]wohne ich in {new_city} ({new_postal_code}), {new_street}. Bitte Post nur noch dorthin."),
    T("adresse_en_1", "adressaenderung", "en", "Change of address",
      "I have moved. [[From {valid_from} ]]my new address is {new_street}, {new_postal_code} {new_city}."
      "[[ Date of birth for verification: {birth_date}.]]"),
    T("adresse_en_2", "adressaenderung", "en", "New address",
      "Please update my address:\n{new_street}\n{new_postal_code} {new_city}\n[[Previous address: {old_address}\n]][[Effective: {valid_from}]]"),
    T("adresse_en_3", "adressaenderung", "en", "Moving",
      "just to let you know we moved to {new_street}, {new_city} {new_postal_code}[[ on {valid_from}]]."),

    # --- Kündigung ----------------------------------------------------------------------------------
    T("kuendigung_de_1", "kuendigung", "de", "Kündigung[[ {contract_number}]]",
      "hiermit kündige ich {product_name}[[ mit der Vertragsnummer {contract_number}]] fristgerecht"
      "[[ zum {cancellation_date}]]. [[Grund: {cancellation_reason}. ]]Bitte bestätigen Sie mir die Kündigung schriftlich."),
    T("kuendigung_de_2", "kuendigung", "de", "Vertrag beenden",
      "ich möchte {product_name} beenden. [[Vertrag: {contract_number}. ]][[Bitte zum {cancellation_date}. ]]"
      "[[{cancellation_reason_cap}.]]"),
    T("kuendigung_de_3", "kuendigung", "de", "Kündigung zum nächstmöglichen Termin",
      "Betreff: {product_name}\n[[Vertragsnummer: {contract_number}\n]]\nhiermit kündige ich den o. g. Vertrag "
      "[[zum {cancellation_date}, hilfsweise ]]zum nächstmöglichen Termin.[[ {cancellation_reason_cap}.]]"),
    T("kuendigung_de_4", "kuendigung", "de", "Abo kündigen",
      "bitte {product_name} kündigen[[, Nr. {contract_number}]]. [[Ende spätestens {cancellation_date}. ]]danke"),
    T("kuendigung_de_5", "kuendigung", "de", "Sonderkündigung",
      "aufgrund {cancellation_reason_gen} mache ich von meinem Sonderkündigungsrecht Gebrauch und kündige {product_name}"
      "[[ ({contract_number})]][[ mit Wirkung zum {cancellation_date}]]."),
    T("kuendigung_en_1", "kuendigung", "en", "Cancellation[[ {contract_number}]]",
      "I hereby cancel {product_name}[[ (contract {contract_number})]][[ effective {cancellation_date}]]. Please confirm."),
    T("kuendigung_en_2", "kuendigung", "en", "Terminate subscription",
      "Please terminate {product_name}[[ as of {cancellation_date}]]. [[Contract number: {contract_number}.]]"),
    T("kuendigung_en_3", "kuendigung", "en", "Notice of termination",
      "This is my notice of termination for {product_name}. [[Ref: {contract_number}. ]][[End date: {cancellation_date}.]]"),

    # --- Terminanfrage ------------------------------------------------------------------------------
    T("termin_de_1", "terminanfrage", "de", "Terminanfrage",
      "ich würde gern einen Termin vereinbaren[[ wegen {appointment_topic}]]. [[Passt Ihnen der {appointment_date}?]]"
      "[[ Uhrzeit am liebsten {appointment_time}.]]"),
    T("termin_de_2", "terminanfrage", "de", "Rückruf erbeten",
      "können Sie mich bitte zurückrufen[[, es geht um {appointment_topic}]]? [[Am besten am {appointment_date}]]"
      "[[ ab {appointment_time}]]."),
    T("termin_de_3", "terminanfrage", "de", "Besprechung[[ am {appointment_date}]]",
      "für ein Gespräch über {appointment_topic} schlage ich [[den {appointment_date} ]][[um {appointment_time} ]]vor. "
      "Alternativ bin ich flexibel."),
    T("termin_de_4", "terminanfrage", "de", "Termin vereinbaren",
      "Anliegen: {appointment_topic}\n[[Wunschtermin: {appointment_date}]][[, {appointment_time}]]\nBitte um kurze Bestätigung."),
    T("termin_de_5", "terminanfrage", "de", "Vor-Ort-Termin",
      "wann könnten Sie vorbeikommen? Es geht um {appointment_topic}. [[Ich bin am {appointment_date} ]][[ab {appointment_time} ]]zu Hause."),
    T("termin_en_1", "terminanfrage", "en", "Meeting request",
      "I would like to schedule a meeting[[ about {appointment_topic}]]. [[Would {appointment_date} work for you?]][[ Ideally at {appointment_time}.]]"),
    T("termin_en_2", "terminanfrage", "en", "Call back",
      "Could you call me back regarding {appointment_topic}? [[I'm available on {appointment_date}]][[ after {appointment_time}]]."),
    T("termin_en_3", "terminanfrage", "en", "Appointment",
      "Topic: {appointment_topic}\n[[Preferred date: {appointment_date}\n]][[Preferred time: {appointment_time}]]"),

    # --- Reklamation --------------------------------------------------------------------------------
    T("reklamation_de_1", "reklamation", "de", "Reklamation[[ {order_number}]]",
      "ich habe[[ mit der Bestellung {order_number}]] {product} erhalten, aber {issue}. {resolution_text}"),
    T("reklamation_de_2", "reklamation", "de", "Ware defekt",
      "leider gibt es mit {product} ein Problem: {issue}. [[Bestellnummer: {order_number}. ]]{resolution_text}"),
    T("reklamation_de_3", "reklamation", "de", "Beschwerde",
      "ich bin wirklich verärgert. Mit {product} [[aus Bestellung {order_number} ]]stimmt etwas nicht: {issue}. "
      "{resolution_text}"),
    T("reklamation_de_4", "reklamation", "de", "Mangelanzeige",
      "Bestellung: [[{order_number}]]\nArtikel: {product}\nMangel: {issue}\nWunsch: {resolution_text}"),
    T("reklamation_de_5", "reklamation", "de", "falsche Lieferung",
      "hallo, bei der Lieferung ({product}) gibt es ein Problem: {issue}. [[Best.-Nr. {order_number}. ]]{resolution_text}"),
    T("reklamation_en_1", "reklamation", "en", "Complaint[[ {order_number}]]",
      "I received {product}[[ (order {order_number})]], but {issue}. {resolution_text}"),
    T("reklamation_en_2", "reklamation", "en", "Defective item",
      "Unfortunately there is a problem with {product}: {issue}. [[Order number: {order_number}. ]]{resolution_text}"),
    T("reklamation_en_3", "reklamation", "en", "Wrong delivery",
      "Order [[{order_number}]] - {product}: {issue}. {resolution_text}"),

    # --- Spam / irrelevant --------------------------------------------------------------------------
    T("spam_de_1", "spam", "de", "Nur heute: 70 % Rabatt!",
      "Sichern Sie sich jetzt unsere exklusiven Angebote mit bis zu 70 % Rabatt. Klicken Sie hier: {url}\n"
      "Sie erhalten diesen Newsletter, weil Sie sich angemeldet haben. Abmelden: {url}"),
    T("spam_de_2", "spam", "de", "Ihr Konto wurde gesperrt",
      "aufgrund ungewöhnlicher Aktivitäten wurde Ihr Konto vorübergehend gesperrt. Bitte bestätigen Sie Ihre Daten "
      "innerhalb von 24 Stunden unter {url}, sonst wird Ihr Konto endgültig gelöscht."),
    T("spam_de_3", "spam", "de", "Mehr Kunden durch SEO",
      "ich habe mir Ihre Website angesehen und sehe großes Potenzial. Mit unserem SEO-Paket landen Sie auf Platz 1 bei Google. "
      "Kurzes Telefonat diese Woche? Hier mein Kalender: {url}"),
    T("spam_de_4", "spam", "de", "Gewinnbenachrichtigung",
      "Herzlichen Glückwunsch! Sie wurden als Gewinner unserer Verlosung ausgewählt. Um Ihren Preis zu erhalten, "
      "füllen Sie bitte das Formular aus: {url}"),
    T("spam_de_5", "spam", "de", "Einladung: Webinar Digitalisierung",
      "am Donnerstag zeigen wir in unserem kostenlosen Webinar, wie KI Ihren Vertrieb verändert. Jetzt Platz sichern: {url}"),
    T("spam_en_1", "spam", "en", "Limited offer",
      "Don't miss our Black Friday deals - up to 80% off! Shop now: {url}\nUnsubscribe: {url}"),
    T("spam_en_2", "spam", "en", "Security alert",
      "We detected a login from a new device. If this wasn't you, verify your account immediately at {url}."),
    T("spam_en_3", "spam", "en", "Partnership opportunity",
      "We help companies like yours grow revenue by 300%. Book a free demo: {url}"),

    # --- Sonstiges ----------------------------------------------------------------------------------
    T("sonst_de_1", "sonstiges", "de", "Frage zu Öffnungszeiten",
      "haben Sie zwischen den Jahren geöffnet? Ich konnte auf der Website nichts dazu finden."),
    T("sonst_de_2", "sonstiges", "de", "Lob",
      "ich wollte mich einfach mal für den tollen Service bedanken. Ihre Mitarbeiterin {staff_name} war sehr freundlich."),
    T("sonst_de_3", "sonstiges", "de", "Praktikum",
      "ich interessiere mich für ein Praktikum in Ihrem Unternehmen. Gibt es dafür einen Ansprechpartner?"),
    T("sonst_de_4", "sonstiges", "de", "Rückfrage",
      "kurze Frage: Akzeptieren Sie auch Zahlungen per PayPal? [[Meine Kundennummer ist {customer_number}.]]"),
    T("sonst_de_5", "sonstiges", "de", "Parkplätze",
      "gibt es bei Ihnen Parkplätze für Besucher, oder sollte ich lieber mit der Bahn kommen?"),
    T("sonst_en_1", "sonstiges", "en", "Question",
      "Do you ship to Austria and Switzerland as well?"),
    T("sonst_en_2", "sonstiges", "en", "Thank you",
      "Just wanted to say thanks to {staff_name} for the quick help last week."),
    T("sonst_en_3", "sonstiges", "en", "Information",
      "Where can I find your terms and conditions in English?"),
)

TEMPLATE_BY_FAMILY = {t.family: t for t in TEMPLATES}
