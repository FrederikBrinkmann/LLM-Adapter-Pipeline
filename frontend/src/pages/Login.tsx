import { useState, type FormEvent } from "react";
import { useAuth } from "../auth";
import { Alert, useAction } from "../components/ui";

export default function Login() {
  const { login } = useAuth();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const { busy, error, run } = useAction();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(() => login(email.trim(), password));
  };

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
        <form onSubmit={submit}>
          <h1>Anmelden</h1>
          <label className="field">E-Mail<input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></label>
          <label className="field">Passwort<input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
          <Alert>{error}</Alert>
          <button className="btn" type="submit" disabled={busy}>{busy ? "Wird angemeldet …" : "Anmelden"}</button>
        </form>
      </main>
    </div>
  );
}
