"""E-Rechnung (CII oder UBL) als lesbaren Rechnungstext darstellen (Anhang-Szenario ohne OCR).

Liest nur Elemente nach lokalem Namen, ignoriert Namensräume. XML mit DOCTYPE/ENTITY wird abgelehnt
(keine Entitäten aus fremden Dateien).
"""
from __future__ import annotations

import xml.etree.ElementTree as ET
from decimal import Decimal


class UnsafeXML(ValueError):
    pass


def parse(xml_text: str) -> ET.Element:
    if "<!DOCTYPE" in xml_text or "<!ENTITY" in xml_text:
        raise UnsafeXML("DOCTYPE/ENTITY nicht erlaubt")
    return ET.fromstring(xml_text)


def local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def find(node: ET.Element | None, *path: str) -> ET.Element | None:
    """Erstes Element entlang eines Pfads lokaler Namen (jede Stufe beliebig tief)."""
    for name in path:
        if node is None:
            return None
        node = next((el for el in node.iter() if local(el.tag) == name and el is not node), None)
    return node


def text(node: ET.Element | None, *path: str) -> str | None:
    el = find(node, *path) if path else node
    if el is None:
        return None
    value = "".join(el.itertext()).strip()
    return value or None


def findall(node: ET.Element | None, name: str) -> list[ET.Element]:
    return [el for el in node.iter() if local(el.tag) == name] if node is not None else []


def de_amount(value: str | None) -> str | None:
    if value is None:
        return None
    q = Decimal(value).quantize(Decimal("0.01"))
    sign = "-" if q < 0 else ""
    whole, cents = f"{abs(q)}".split(".")
    return f"{sign}{int(whole):,}".replace(",", ".") + f",{cents}"


def de_date(value: str | None) -> str | None:
    if not value:
        return None
    v = value.strip()
    if len(v) == 8 and v.isdigit():
        return f"{v[6:8]}.{v[4:6]}.{v[0:4]}"
    if len(v) >= 10 and v[4] == "-":
        return f"{v[8:10]}.{v[5:7]}.{v[0:4]}"
    return v


def _party_cii(party: ET.Element | None) -> list[str]:
    if party is None:
        return []
    lines = [text(party, "Name")]
    addr = find(party, "PostalTradeAddress")
    if addr is not None:
        lines.append(text(addr, "LineOne"))
        lines.append(" ".join(filter(None, [text(addr, "PostcodeCode"), text(addr, "CityName")])))
    contact = find(party, "DefinedTradeContact")
    if contact is not None:
        phone, mail = text(contact, "CompleteNumber"), text(contact, "URIID")
        if phone:
            lines.append(f"Tel.: {phone}")
        if mail:
            lines.append(f"E-Mail: {mail}")
    for reg in findall(party, "SpecifiedTaxRegistration"):
        rid = find(reg, "ID")
        if rid is not None and rid.text:
            label = "USt-IdNr." if rid.get("schemeID") == "VA" else "Steuernummer"
            lines.append(f"{label}: {rid.text.strip()}")
    return [line for line in lines if line]


def render_cii(root: ET.Element) -> str:
    doc = find(root, "ExchangedDocument")
    type_code = text(doc, "TypeCode")
    title = {"381": "GUTSCHRIFT", "384": "RECHNUNGSKORREKTUR", "326": "TEILRECHNUNG", "875": "TEILRECHNUNG"}.get(
        type_code or "", "RECHNUNG")
    agreement = find(root, "ApplicableHeaderTradeAgreement")
    settlement = find(root, "ApplicableHeaderTradeSettlement")
    currency = text(settlement, "InvoiceCurrencyCode") or "EUR"
    out = _party_cii(find(agreement, "SellerTradeParty"))
    out += ["", "An:"] + _party_cii(find(agreement, "BuyerTradeParty"))
    out += ["", title, f"Rechnungsnummer: {text(doc, 'ID')}",
            f"Rechnungsdatum: {de_date(text(doc, 'IssueDateTime', 'DateTimeString'))}"]
    ref = text(agreement, "BuyerReference")
    if ref:
        out.append(f"Käuferreferenz: {ref}")
    out.append("")
    for i, line in enumerate(findall(root, "IncludedSupplyChainTradeLineItem"), 1):
        name = text(line, "SpecifiedTradeProduct", "Name") or "Position"
        qty_el = find(line, "BilledQuantity")
        qty = f"{Decimal(qty_el.text.strip()).normalize():f} {qty_el.get('unitCode', '')}".strip() if qty_el is not None and qty_el.text else ""
        amount = de_amount(text(line, "LineTotalAmount"))
        out.append(f"{i}. {name}  {qty}  {amount} {currency}")
    summation = find(settlement, "SpecifiedTradeSettlementHeaderMonetarySummation")
    out.append("")
    for label, el in (("Summe Positionen", "LineTotalAmount"), ("Nettobetrag", "TaxBasisTotalAmount")):
        value = text(summation, el)
        if value:
            out.append(f"{label}: {de_amount(value)} {currency}")
    for tax in findall(settlement, "ApplicableTradeTax"):
        rate, amount = text(tax, "RateApplicablePercent"), text(tax, "CalculatedAmount")
        if amount is not None:
            out.append(f"USt {rate or '?'} %: {de_amount(amount)} {currency}")
    for label, el in (("Steuerbetrag gesamt", "TaxTotalAmount"), ("Gesamtbetrag", "GrandTotalAmount"),
                      ("Bereits gezahlt", "TotalPrepaidAmount"), ("Zahlbetrag", "DuePayableAmount")):
        value = text(summation, el)
        if value:
            out.append(f"{label}: {de_amount(value)} {currency}")
    terms = find(settlement, "SpecifiedTradePaymentTerms")
    if terms is not None:
        desc = text(terms, "Description")
        due = text(terms, "DueDateDateTime", "DateTimeString")
        if desc:
            out.append(f"Zahlungsbedingungen: {desc}")
        if due:
            out.append(f"Fällig am: {de_date(due)}")
    for means in findall(settlement, "SpecifiedTradeSettlementPaymentMeans"):
        iban, bic = text(means, "IBANID"), text(means, "BICID")
        if iban:
            out.append(f"IBAN: {iban}" + (f"  BIC: {bic}" if bic else ""))
    return "\n".join(out).strip() + "\n"


def render_ubl(root: ET.Element) -> str:
    supplier = find(root, "AccountingSupplierParty")
    customer = find(root, "AccountingCustomerParty")
    currency = text(root, "DocumentCurrencyCode") or "EUR"
    out = [text(supplier, "RegistrationName") or text(supplier, "Name") or "",
           text(supplier, "StreetName") or "", " ".join(filter(None, [text(supplier, "PostalZone"), text(supplier, "CityName")]))]
    vat = text(supplier, "PartyTaxScheme", "CompanyID")
    if vat:
        out.append(f"USt-IdNr.: {vat}")
    out += ["", "An:", text(customer, "RegistrationName") or text(customer, "Name") or ""]
    out += ["", "RECHNUNG", f"Rechnungsnummer: {text(root, 'ID')}", f"Rechnungsdatum: {de_date(text(root, 'IssueDate'))}"]
    due = text(root, "DueDate")
    total = find(root, "LegalMonetaryTotal")
    out.append("")
    for label, el in (("Nettobetrag", "TaxExclusiveAmount"), ("Gesamtbetrag", "TaxInclusiveAmount"),
                      ("Zahlbetrag", "PayableAmount")):
        value = text(total, el)
        if value:
            out.append(f"{label}: {de_amount(value)} {currency}")
    tax = text(find(root, "TaxTotal"), "TaxAmount")
    if tax:
        out.append(f"USt: {de_amount(tax)} {currency}")
    if due:
        out.append(f"Fällig am: {de_date(due)}")
    iban = text(find(root, "PayeeFinancialAccount"), "ID")
    if iban:
        out.append(f"IBAN: {iban}")
    return "\n".join(line for line in out if line is not None).strip() + "\n"


def render(xml_text: str) -> str:
    root = parse(xml_text)
    return render_cii(root) if local(root.tag) == "CrossIndustryInvoice" else render_ubl(root)
