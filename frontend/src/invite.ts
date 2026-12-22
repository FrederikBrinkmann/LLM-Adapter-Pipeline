import { APP_BASE } from "./api";

// Einladungslinks tragen das Token im Fragment: <App>/einladung#<token>. Das Fragment geht nie an einen
// Server, steht in keinem Log und in keinem Referer. Beim Start wandert das Token in den sessionStorage
// (nur dieser Tab) und verschwindet aus der Adresszeile; so übersteht es auch die Anmeldung bei Keycloak,
// ohne in `next` zu landen.
const KEY = "ilab_invite";
const TOKEN = /^[A-Za-z0-9_-]{20,200}$/;

export function captureInviteToken(): void {
  const base = APP_BASE.replace(/\/$/, "");
  const path = window.location.pathname.replace(/\/$/, "");
  if (path.startsWith(`${base}/einladung/`)) {
    // Alter Link mit dem Token im Pfad: gilt nicht mehr, und das Token soll aus Adresszeile und Verlauf
    clearInvite();
    window.history.replaceState(window.history.state, "", `${base}/einladung`);
    return;
  }
  if (path !== `${base}/einladung`) return;
  const token = window.location.hash.replace(/^#/, "");
  if (!token) return;
  if (TOKEN.test(token)) {
    try {
      sessionStorage.setItem(KEY, token);
    } catch {
      // ohne sessionStorage geht die Einladung nach der Anmeldung verloren; die Seite sagt das
    }
  }
  window.history.replaceState(window.history.state, "", window.location.pathname + window.location.search);
}

export function pendingInvite(): string | null {
  try {
    return sessionStorage.getItem(KEY);
  } catch {
    return null;
  }
}

export function clearInvite(): void {
  try {
    sessionStorage.removeItem(KEY);
  } catch {
    // nichts zu tun
  }
}
