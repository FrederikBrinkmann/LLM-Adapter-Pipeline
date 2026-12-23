import { useState, type FormEvent } from "react";
import { useLocation } from "react-router-dom";
import { loginUrl, useAuth } from "../auth";
import { pendingInvite } from "../invite";
import { LegalFooter, ProtoHint } from "../components/Legal";
import { AsyncButton, useAsyncSubmit } from "../components/motion";
import { Alert, Loading, useAction } from "../components/ui";

// Codes aus der Rückleitung des Backends (?fehler=...). Unbekannte Werte zeigen den allgemeinen Text.
const ERRORS: Record<string, string> = {
  agb: "Die AGB müssen akzeptiert werden, damit du dich anmelden kannst. Melde dich erneut an und stimme den Bedingungen zu.",
  "kein-zugang": "Für dieses Konto ist kein Zugang zu Inbound Lab freigeschaltet.",
  abgelaufen: "Die Anmeldung hat zu lange gedauert oder wurde in einem anderen Fenster begonnen. Bitte versuche es noch einmal.",
  "nicht-verfuegbar": "Die Anmeldung ist gerade nicht erreichbar. Bitte versuche es später noch einmal.",
  anmeldung: "Die Anmeldung hat nicht geklappt. Bitte versuche es noch einmal.",
  google: "Die Anmeldung mit Google ist für Inbound Lab nicht möglich. Bitte registrieren Sie sich mit E-Mail und Passwort oder nutzen Sie Ihr RAUM5-Konto.",
};

/** Ziel nach der Anmeldung: die aufgerufene Seite, außer der Anmeldeseite selbst. */
function nextPath(pathname: string, search: string): string {
  if (pathname === "/login" || pathname.startsWith("/login/")) return "/";
  // Einladungen: das Token bleibt im sessionStorage, nie in `next` (alte Links hatten es im Pfad)
  if (pathname === "/einladung" || pathname.startsWith("/einladung/")) return "/einladung";
  const params = new URLSearchParams(search);
  params.delete("fehler");
  const query = params.toString();
  return pathname + (query ? `?${query}` : "");
}

export default function Login() {
  const { config } = useAuth();
  const location = useLocation();
  const code = new URLSearchParams(location.search).get("fehler");
  const message = code ? ERRORS[code] ?? ERRORS.anmeldung : null;
  const next = nextPath(location.pathname, location.search);
  const invited = location.pathname === "/einladung" && pendingInvite() !== null;

  return (
    <div className="login">
      <section className="login-art">
        <div className="logo"><i />Inbound Lab</div>
        <div className="stack loose">
          <h1>Aus Mails werden fertige Vorgänge</h1>
          <div className="login-mini" aria-hidden>
            <div><b>Mail</b>am <mark>14.12.</mark> ist bei uns ein <mark>Rohr geplatzt</mark></div>
            <span className="arrow">→</span>
            <div><b>Erkannt</b>Datum 14.12.<br />Ursache Rohrbruch</div>
            <span className="arrow">→</span>
            <div><b>Zielsystem</b>Neuer Schaden angelegt</div>
          </div>
        </div>
        <p>Was sicher erkannt ist, geht direkt ins Zielsystem. Alles andere prüft ein Mensch.</p>
      </section>
      <main className="login-form">
        <div className="stack" style={{ width: "min(380px, 100%)" }}>
          <h1>Anmelden</h1>
          {invited && <Alert kind="info">Du wurdest eingeladen. Melde dich an, um die Einladung anzunehmen.</Alert>}
          {message && <Alert>{message}</Alert>}
          {!config && <Loading />}
          {config?.mode === "oidc" && <OidcLogin next={next} google={config.google} />}
          {config?.mode === "password" && <PasswordLogin />}
          <ProtoHint />
          <LegalFooter />
        </div>
      </main>
    </div>
  );
}

function OidcLogin({ next, google }: { next: string; google: boolean }) {
  return (
    <div className="login-alt">
      <p className="muted small">
        Neu hier? Mit dem RAUM5-Konto bekommst du eine eigene Sandbox mit Beispielen. Ein Konto kannst du bei der Anmeldung anlegen.
      </p>
      <a className="btn" href={loginUrl("kunden", next)}>Mit RAUM5-Konto anmelden</a>
      {google && (
        <>
          <div className="or">oder</div>
          <a className="btn ghost" href={loginUrl("kunden", next, true)}>Mit Google anmelden</a>
        </>
      )}
      <a className="login-staff" href={loginUrl("staff", next)}>RAUM5-Team</a>
    </div>
  );
}

/** Nur in der lokalen Entwicklung (LLM_PIPELINE_AUTH_MODE=password). */
function PasswordLogin() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const action = useAction();
  const { error, run } = action;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    return run(() => login(email.trim(), password));
  };

  const submitting = useAsyncSubmit(submit, action);
  return (
    <form onSubmit={submitting.onSubmit} className="stack">
      <label className="field">E-Mail<input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></label>
      <label className="field">Passwort<input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
      <Alert>{error}</Alert>
      <AsyncButton className="btn" type="submit" control={submitting.control} action={action} pendingLabel="Wird angemeldet …" successLabel="Angemeldet">Anmelden</AsyncButton>
    </form>
  );
}
