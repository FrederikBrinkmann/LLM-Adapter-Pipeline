import { useState, type FormEvent } from "react";
import { patch, post, type Tenant } from "../api";
import { useAuth } from "../auth";
import { Alert, Empty, PageHead, useAction } from "../components/ui";

const MIN_PASSWORD = 10;

export default function Settings() {
  const { tenant } = useAuth();
  return (
    <>
      <PageHead title="Einstellungen" />
      <div className="grid2">
        {tenant && <SenderCard key={tenant.id} tenant={tenant} />}
        <PasswordCard />
        <TenantCard tenant={tenant} />
      </div>
    </>
  );
}

function SenderCard({ tenant }: { tenant: Tenant }) {
  const { reload } = useAuth();
  const [senderName, setSenderName] = useState(tenant.settings.sender_name ?? "");
  const [signature, setSignature] = useState(tenant.settings.signature ?? "");
  const [saved, setSaved] = useState(false);
  const { busy, error, run } = useAction();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setSaved(false);
    void run(async () => {
      await patch("/tenant/settings", { sender_name: senderName.trim(), signature });
      await reload();
      setSaved(true);
    });
  };

  return (
    <form className="card stack" onSubmit={submit}>
      <div>
        <h2>Absender für Nachfragen</h2>
        <p className="muted small" style={{ marginTop: 4 }}>
          Name und Signatur, mit denen Rückfragen an Kunden versendet werden.
        </p>
      </div>
      <label className="field">
        Absendername
        <input value={senderName} onChange={(e) => setSenderName(e.target.value)} />
      </label>
      <label className="field">
        Signatur
        <textarea rows={5} value={signature} onChange={(e) => setSignature(e.target.value)} />
      </label>
      <Alert>{error}</Alert>
      {saved && <Alert kind="ok">Gespeichert.</Alert>}
      <div className="row end">
        <button className="btn" type="submit" disabled={busy}>{busy ? "Speichere …" : "Speichern"}</button>
      </div>
    </form>
  );
}

function PasswordCard() {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [repeat, setRepeat] = useState("");
  const [done, setDone] = useState(false);
  const { busy, error, setError, run } = useAction();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    setDone(false);
    if (next.length < MIN_PASSWORD) {
      setError(`Neues Passwort: mindestens ${MIN_PASSWORD} Zeichen`);
      return;
    }
    if (next !== repeat) {
      setError("Die neuen Passwörter stimmen nicht überein.");
      return;
    }
    void run(async () => {
      await post("/auth/password", { current_password: current, new_password: next });
      setCurrent("");
      setNext("");
      setRepeat("");
      setDone(true);
    });
  };

  return (
    <form className="card stack" onSubmit={submit}>
      <div>
        <h2>Eigenes Passwort ändern</h2>
        <p className="muted small" style={{ marginTop: 4 }}>Mindestens {MIN_PASSWORD} Zeichen.</p>
      </div>
      <label className="field">
        Aktuelles Passwort
        <input type="password" autoComplete="current-password" value={current} onChange={(e) => setCurrent(e.target.value)} required />
      </label>
      <label className="field">
        Neues Passwort
        <input type="password" autoComplete="new-password" value={next} onChange={(e) => setNext(e.target.value)} required />
      </label>
      <label className="field">
        Neues Passwort wiederholen
        <input type="password" autoComplete="new-password" value={repeat} onChange={(e) => setRepeat(e.target.value)} required />
      </label>
      <Alert>{error}</Alert>
      {done && <Alert kind="ok">Passwort wurde geändert.</Alert>}
      <div className="row end">
        <button className="btn" type="submit" disabled={busy}>{busy ? "Ändere …" : "Passwort ändern"}</button>
      </div>
    </form>
  );
}

function TenantCard({ tenant }: { tenant: Tenant | null }) {
  return (
    <div className="card stack">
      <h2>Mandant</h2>
      {tenant ? (
        <dl className="kv" style={{ margin: 0 }}>
          <dt>Name</dt>
          <dd>{tenant.name}</dd>
          <dt>Slug</dt>
          <dd className="mono">{tenant.slug}</dd>
          <dt>ID</dt>
          <dd className="mono">{tenant.id}</dd>
        </dl>
      ) : (
        <Empty>Kein Mandant gewählt.</Empty>
      )}
    </div>
  );
}
