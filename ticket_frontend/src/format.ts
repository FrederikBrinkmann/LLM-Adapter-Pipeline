import type { RecordItem, Status } from "./api";

export const STATUS_LABELS: Record<Status, string> = {
  neu: "Neu",
  in_bearbeitung: "In Bearbeitung",
  wartet: "Wartet",
  erledigt: "Erledigt",
};

export const STATUSES: Status[] = ["neu", "in_bearbeitung", "wartet", "erledigt"];

const COLLECTION_LABELS: Record<string, string> = {
  schaeden: "Schäden",
  tickets: "Tickets",
  auftraege: "Aufträge",
  crm_leads: "CRM-Leads",
};

const PRIORITY_LABELS: Record<string, string> = {
  low: "Niedrig",
  medium: "Mittel",
  high: "Hoch",
  urgent: "Dringend",
};

const TITLE_KEYS = ["title", "subject", "note", "task", "summary"];

export function collectionLabel(name: string): string {
  return COLLECTION_LABELS[name] ?? name;
}

export function formatDate(iso: string): string {
  const date = new Date(iso);
  if (Number.isNaN(date.getTime())) return "–";
  return date.toLocaleString("de-DE", {
    day: "2-digit",
    month: "2-digit",
    year: "numeric",
    hour: "2-digit",
    minute: "2-digit",
  });
}

export function recordTitle(record: RecordItem): string {
  for (const key of TITLE_KEYS) {
    const value = record.data[key];
    if (typeof value === "string" && value.trim() !== "") return value;
  }
  return `Datensatz #${record.id}`;
}

export function priorityLabel(value: unknown): string {
  if (typeof value !== "string" || value === "") return "–";
  return PRIORITY_LABELS[value] ?? value;
}

export function priorityClass(value: unknown): string {
  return typeof value === "string" && value in PRIORITY_LABELS ? `prio-${value}` : "prio-none";
}

/** Erste skalare Schlüssel (string/number), die nicht schon als Titel oder Priorität erscheinen. Maximal 3. */
export function extraColumns(records: RecordItem[]): string[] {
  const excluded = new Set([...TITLE_KEYS, "priority"]);
  const order: string[] = [];
  const scalarKeys = new Set<string>();
  for (const record of records) {
    for (const [key, value] of Object.entries(record.data)) {
      if (excluded.has(key)) continue;
      if (!order.includes(key)) order.push(key);
      if (typeof value === "string" || typeof value === "number") scalarKeys.add(key);
    }
  }
  return order.filter((key) => scalarKeys.has(key)).slice(0, 3);
}

export function scalarText(value: unknown): string {
  if (typeof value === "string" || typeof value === "number") {
    return value === "" ? "–" : String(value);
  }
  return "–";
}

export function humanizeKey(key: string): string {
  const spaced = key.replace(/_/g, " ").trim();
  return spaced.charAt(0).toUpperCase() + spaced.slice(1);
}
