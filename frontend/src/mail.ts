// Mail-Konten: Vorlagen für Anbieter, Erklärungen der Zugriffsmodi, Prüfung des Formulars.
import type { AccessMode, DataLocation, MailProtocol, ModelInfo, TlsMode } from "./api";

export interface ServerPreset {
  key: string;
  label: string;
  hint: string;
  imap: { host: string; port: number; tls: TlsMode };
  pop3: { host: string; port: number; tls: TlsMode };
  smtp: { host: string; port: number; tls: TlsMode };
}

// Posteo: Werte aus Anleitungen Dritter (u. a. teltarif, BlueMail) bestätigt; die Hilfeseite von
// Posteo selbst war beim Erstellen nicht abrufbar. Vor dem Einsatz mit posteo.de/hilfe abgleichen.
export const PRESETS: ServerPreset[] = [
  {
    key: "posteo",
    label: "Posteo",
    hint: "Benutzername ist deine vollständige Posteo-Adresse. SMTP alternativ Port 587 mit STARTTLS.",
    imap: { host: "posteo.de", port: 993, tls: "ssl" },
    pop3: { host: "posteo.de", port: 995, tls: "ssl" },
    smtp: { host: "posteo.de", port: 465, tls: "ssl" },
  },
];

export const ACCESS_MODES: { key: AccessMode; label: string; text: string }[] = [
  {
    key: "read_only",
    label: "Nur lesen",
    text: "Inbound Lab liest neue Mails und verändert nichts im Postfach: keine Gelesen-Markierung, kein Verschieben, "
      + "kein Löschen. Antworten kannst du entwerfen und selbst in dein Mailprogramm kopieren.",
  },
  {
    key: "drafts",
    label: "Entwürfe ablegen",
    text: "Zusätzlich legt Inbound Lab auf deinen Klick einen Antwortentwurf im Entwurfsordner des Postfachs ab. "
      + "Senden tust du selbst aus deinem Mailprogramm. Nur mit IMAP.",
  },
  {
    key: "send_with_approval",
    label: "Senden nach Freigabe",
    text: "Zusätzlich kann eine geprüfte Antwort nach ausdrücklicher Bestätigung über SMTP an den Absender gehen; "
      + "eine Kopie landet im Gesendet-Ordner. Automatisch wird nie gesendet.",
  },
];

export const ACCESS_MODE_LABEL: Record<AccessMode, string> = {
  read_only: "Nur lesen", drafts: "Entwürfe ablegen", send_with_approval: "Senden nach Freigabe",
};
export const PROTOCOL_LABEL: Record<MailProtocol, string> = { imap: "IMAP", pop3: "POP3" };
export const TLS_LABEL: Record<TlsMode, string> = { ssl: "SSL/TLS", starttls: "STARTTLS" };

const LOCATION_LABEL: Record<DataLocation, string> = {
  local: "eigener Server", eu: "EU", us: "USA (Drittland)", cn: "China (Drittland)",
};

export function locationLabel(model: Pick<ModelInfo, "data_location">): string {
  return model.data_location ? LOCATION_LABEL[model.data_location] : "Datenort nicht angegeben";
}

/** Hinweis bei der Modellwahl; null, wenn die Daten in der EU oder auf dem eigenen Server bleiben. */
export function locationWarning(model: ModelInfo | undefined): string | null {
  if (!model) return null;
  if (model.third_country) {
    return `Achtung: ${model.display_name} verarbeitet die Mails außerhalb der EU (${locationLabel(model)}). `
      + "Nur mit Testdaten verwenden, nicht mit echten Kundenmails.";
  }
  if (!model.data_location) return "Für dieses Modell ist nicht angegeben, wo es die Mails verarbeitet.";
  return null;
}

export interface MailboxForm {
  name: string; protocol: MailProtocol; host: string; port: string; tlsMode: TlsMode; tls13Only: boolean;
  trustedAuthserv: string;
  username: string; password: string; folder: string; accessMode: AccessMode;
  draftsFolder: string; sentFolder: string;
  smtpHost: string; smtpPort: string; smtpTlsMode: TlsMode; smtpSameLogin: boolean;
  smtpUsername: string; smtpPassword: string; fromEmail: string; fromName: string;
  initialSyncDays: string; maxMessages: string; maxMegabytes: string; pollInterval: string;
  useCaseId: string; modelId: string; active: boolean;
}
export type FormErrors = Partial<Record<keyof MailboxForm, string>>;

const EMAIL = /^[^@\s<>,;"']+@[^@\s<>,;"']+\.[^@\s<>,;"']+$/;
const HOST = /^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$/i;

function inRange(value: string, min: number, max: number): boolean {
  const n = Number(value);
  return value.trim() !== "" && Number.isInteger(n) && n >= min && n <= max;
}

/** Prüft das Formular wie das Backend; existing: beim Bearbeiten sind Passwörter schon gesetzt. */
export function validateMailbox(f: MailboxForm, existing?: { password_set: boolean; smtp_password_set: boolean }): FormErrors {
  const e: FormErrors = {};
  if (f.name.trim().length < 2) e.name = "Mindestens 2 Zeichen";
  if (!HOST.test(f.host.trim())) e.host = "Nur ein Hostname, z. B. posteo.de";
  if (!inRange(f.port, 1, 65535)) e.port = "Port von 1 bis 65535";
  if (!f.username.trim()) e.username = "Benutzername fehlt";
  if (!f.password && !existing?.password_set) e.password = "Passwort fehlt";
  if (f.protocol === "imap" && !f.folder.trim()) e.folder = "Ordner fehlt, meist INBOX";
  if (f.accessMode === "drafts" && f.protocol !== "imap") e.accessMode = "Entwürfe ablegen geht nur mit IMAP";
  if (f.accessMode === "send_with_approval") {
    if (!HOST.test(f.smtpHost.trim())) e.smtpHost = "SMTP-Server fehlt";
    if (!inRange(f.smtpPort, 1, 65535)) e.smtpPort = "Port von 1 bis 65535";
    if (!EMAIL.test(f.fromEmail.trim())) e.fromEmail = "Gültige Absenderadresse nötig";
    if (!f.smtpSameLogin) {
      if (!f.smtpUsername.trim()) e.smtpUsername = "SMTP-Benutzer fehlt";
      if (!f.smtpPassword && !existing?.smtp_password_set) e.smtpPassword = "SMTP-Passwort fehlt";
    }
  }
  if (!inRange(f.initialSyncDays, 0, 90)) e.initialSyncDays = "0 bis 90 Tage";
  if (!inRange(f.maxMessages, 1, 500)) e.maxMessages = "1 bis 500";
  if (!inRange(f.maxMegabytes, 1, 25)) e.maxMegabytes = "1 bis 25 MB";
  if (!inRange(f.pollInterval, 15, 3600)) e.pollInterval = "15 bis 3600 Sekunden";
  if (!f.useCaseId) e.useCaseId = "Anwendungsfall wählen";
  return e;
}
