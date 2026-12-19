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
      <form className="card" onSubmit={submit}>
        <div className="logo" style={{ padding: 0 }}><i />Inbound Lab</div>
        <div>
          <h1>Anmelden</h1>
          <p className="muted small" style={{ marginTop: 4 }}>Use-Cases einrichten, Vorgänge prüfen, Zielsysteme anbinden.</p>
        </div>
        <label className="field">E-Mail<input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></label>
        <label className="field">Passwort<input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></label>
        <Alert>{error}</Alert>
        <button className="btn" type="submit" disabled={busy}>{busy ? "Prüfe …" : "Anmelden"}</button>
      </form>
    </div>
  );
}
