/** Deutsche Bezeichnungen für die Anzeige. Die empfangenen Daten selbst bleiben unverändert (siehe Rohdaten). */
// Gleiche Datei liegt in frontend/src/labels.ts (jedes Image baut nur seinen Ordner). Beide gleich halten.
const FIELD_LABELS: Record<string, string> = {
  amount: "Schadenhöhe",
  article_number: "Artikelnummer",
  cancellation_date: "Kündigungsdatum",
  category: "Kategorie",
  change: "Änderung",
  change_description: "Gewünschte Änderung",
  claim_amount: "Schadenhöhe",
  claim_type: "Schadenkategorie",
  claimant: "Versicherungsnehmer",
  claimant_email: "E-Mail",
  claimant_name: "Name des Versicherungsnehmers",
  claimant_phone: "Telefon",
  company: "Firma",
  confidence: "Sicherheit",
  contact: "Ansprechpartner",
  contact_email: "E-Mail",
  contact_name: "Ansprechpartner",
  contract_number: "Vertragsnummer",
  custom_fields: "Weitere Angaben",
  customer: "Kunde",
  customer_email: "E-Mail",
  customer_name: "Kundenname",
  customer_no: "Kundennummer",
  customer_number: "Kundennummer",
  damage_type: "Schadenart",
  date: "Datum",
  delivery_address: "Lieferadresse",
  delivery_date: "Wunschliefertermin",
  description: "Beschreibung",
  desired_resolution: "Gewünschte Lösung",
  email: "E-Mail",
  external_ref: "Bestellzeichen",
  fields: "Angaben",
  inbound: "Inbound Lab",
  inbound_job_id: "Vorgang in Inbound Lab",
  incident: "Schadenfall",
  incident_date: "Schadendatum",
  incident_location: "Schadenort",
  injury: "Verletzung",
  interest: "Interesse",
  issue: "Problem",
  job_id: "Vorgang",
  lead_source: "Quelle",
  lines: "Positionen",
  location: "Ort",
  missing: "Fehlende Angaben",
  missing_fields: "Fehlende Angaben",
  name: "Name",
  note: "Bemerkung",
  order_number: "Bestellnummer",
  order_reference: "Bestellzeichen",
  phone: "Telefon",
  policy_number: "Versicherungsscheinnummer",
  positions: "Positionen",
  priority: "Priorität",
  product: "Produkt",
  quantity: "Menge",
  queue: "Abteilung",
  request_type: "Art des Anliegens",
  requested_delivery: "Wunschliefertermin",
  requested_items: "Angefragte Artikel",
  requester: "Anfragender Kunde",
  sender_email: "Absenderadresse",
  sender_name: "Absender",
  ship_to: "Lieferadresse",
  source: "Quelle",
  subject: "Betreff",
  summary: "Zusammenfassung",
  tags: "Schlagwörter",
  task: "Aufgabe",
  text: "Text",
  third_party: "Geschädigter Dritter",
  title: "Titel",
  topic: "Thema",
  tracking_number: "Sendungsnummer",
  treatment_date: "Behandlungsdatum",
  type: "Art",
  unit: "Einheit",
  use_case: "Use-Case",
};

export const PRIORITY_LABELS: Record<string, string> = {
  low: "Niedrig",
  medium: "Mittel",
  high: "Hoch",
  urgent: "Dringend",
};

const CATEGORIES: Record<string, string> = {
  damage: "Sachschaden",
  medical: "Personenschaden",
  liability: "Haftpflicht",
  other: "Sonstiges",
  shipment_status: "Sendungsstatus",
  complaint: "Reklamation",
  question: "Rückfrage",
  cancellation: "Kündigung",
  order: "Bestellung",
  order_change: "Bestelländerung",
  inquiry: "Angebotsanfrage",
};

/** Feste Werte nur bei diesen Feldern übersetzen, damit freie Texte unberührt bleiben. */
const VALUE_LABELS: Record<string, Record<string, string>> = {
  priority: PRIORITY_LABELS,
  category: CATEGORIES,
  claim_type: CATEGORIES,
  type: CATEGORIES,
  damage_type: {
    wasser: "Wasser", feuer: "Feuer", sturm: "Sturm", einbruch: "Einbruch", kfz: "Kfz", sonstiges: "Sonstiges",
  },
  desired_resolution: {
    ersatz: "Ersatz", erstattung: "Erstattung", reparatur: "Reparatur", gutschrift: "Gutschrift", unklar: "Unklar",
  },
  unit: { stk: "Stück", karton: "Karton", palette: "Palette" },
};

function own(map: Record<string, string> | undefined, key: string): string | undefined {
  return map && Object.prototype.hasOwnProperty.call(map, key) ? map[key] : undefined;
}

/** Unbekannte Felder behalten ihren Namen, nur lesbarer geschrieben. */
export function fieldLabel(key: string): string {
  const known = own(FIELD_LABELS, key);
  if (known) return known;
  const spaced = key.replace(/_/g, " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}

export function fieldValue(key: string, value: unknown): string {
  if (value === null || value === undefined || value === "") return "–";
  if (typeof value === "boolean") return value ? "Ja" : "Nein";
  if (typeof value === "number") {
    if (key === "confidence" && value >= 0 && value <= 1) return `${Math.round(value * 100)} %`;
    // Nummern wie die Vorgangsnummer ohne Tausenderpunkt
    return value.toLocaleString("de-DE", { useGrouping: key.endsWith("amount"), maximumFractionDigits: 10 });
  }
  const text = String(value);
  if (key === "missing" || key === "missing_fields") return own(FIELD_LABELS, text) ?? text;
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(text);
  if (day) return `${day[3]}.${day[2]}.${day[1]}`;
  return own(VALUE_LABELS[key], text) ?? text;
}
