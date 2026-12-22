// Prüfungen für Formulare mit deutschen Meldungen. Die Browser-Validierung bleibt aus (noValidate),
// weil ihre Sprache vom Browser abhängt; das Backend prüft ohnehin noch einmal.

/** Wie EMAIL_PATTERN im Backend: auch interne Domains wie firma.local */
const EMAIL = /^[^@\s]+@[^@\s]+\.[^@\s]+$/;
/** Wie SLUG im Backend (routes/admin.py) */
const SLUG = /^[a-z0-9][a-z0-9-]{1,40}$/;

export function checkEmail(value: string, { required = true } = {}): string | null {
  const v = value.trim();
  if (!v) return required ? "Bitte eine E-Mail-Adresse eingeben." : null;
  if (!EMAIL.test(v)) return "Das sieht nicht wie eine E-Mail-Adresse aus, z. B. name@firma.de.";
  return null;
}

export function checkName(value: string, min = 2): string | null {
  const v = value.trim();
  if (!v) return "Bitte einen Namen eingeben.";
  if (v.length < min) return `Der Name braucht mindestens ${min} Zeichen.`;
  return null;
}

export function checkSlug(value: string): string | null {
  const v = value.trim();
  if (!v) return "Bitte ein Kürzel eingeben.";
  if (!SLUG.test(v)) return "Kürzel: 2 bis 41 Zeichen, nur Kleinbuchstaben, Ziffern und Bindestrich, nicht mit Bindestrich beginnen.";
  return null;
}

export function checkPassword(value: string, min = 10): string | null {
  if (value.length < min) return `Das Passwort braucht mindestens ${min} Zeichen.`;
  return null;
}

/** Sammelt Fehler je Feld; leer heißt gültig. */
export function errorsOf<T extends string>(checks: Record<T, string | null>): Partial<Record<T, string>> {
  return Object.fromEntries(Object.entries(checks).filter(([, v]) => v)) as Partial<Record<T, string>>;
}
