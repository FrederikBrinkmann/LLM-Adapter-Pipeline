import { useState, type FormEvent } from "react";
import { api, formatDate, get, post, ROLE_LABEL, type AccountInfo } from "../api";
import { useAuth } from "../auth";
import { Alert, Loading, PageHead, useAction, useLoad } from "../components/ui";

const MIN_PASSWORD = 10;
const PROVIDER_TEXT: Record<string, string> = {
  kunden: "RAUM5-Konto (Keycloak)",
  staff: "RAUM5-Team (Keycloak)",
  password: "Passwort (nur lokale Entwicklung)",
};

/** /konto – eigenes Konto, Passwort (nur lokal), Konto und Daten löschen. */
export default function Account({ standalone = false }: { standalone?: boolean }) {
  const { config } = useAuth();
  const { data, error, loading } = useLoad(() => get<AccountInfo>("/account"), []);

  return (
    <div className={standalone ? "center-page" : undefined}>
      <div className={standalone ? "stack" : undefined} style={standalone ? { width: "min(720px, 100%)" } : undefined}>
        <PageHead title="Mein Konto" />
        {error && <Alert>{error}</Alert>}
        {loading && !data && <Loading />}
        {data && (
          <div className="stack loose">
            <div className="card stack">
              <h2>Angaben</h2>
              <dl className="kv" style={{ margin: 0 }}>
                <dt>Name</dt><dd>{data.user.name || "–"}</dd>
                <dt>E-Mail</dt><dd>{data.user.email}</dd>
                <dt>Anmeldung über</dt><dd>{PROVIDER_TEXT[data.user.provider] ?? data.user.provider}</dd>
                <dt>Konto seit</dt><dd>{formatDate(data.user.created_at)}</dd>
                {data.user.terms_accepted_at && (<><dt>Bedingungen akzeptiert</dt><dd>{formatDate(data.user.terms_accepted_at)} (Stand {data.user.terms_version})</dd></>)}
              </dl>
              {data.user.provider !== "password" && (
                <p className="muted small">
                  Name, E-Mail, Passwort, Passkeys und die Verknüpfung mit Google verwaltest du in deinem{" "}
                  <a href={data.keycloak_account_url} rel="noopener">RAUM5-Konto</a>.
                </p>
              )}
            </div>
            {config?.mode === "password" && data.user.provider === "password" && <PasswordCard />}
            <DeleteCard info={data} />
          </div>
        )}
      </div>
    </div>
  );
}

function DeleteCard({ info }: { info: AccountInfo }) {
  const [confirm, setConfirm] = useState("");
  const { busy, error, run } = useAction();
  const removed = info.tenants.filter((t) => t.deleted_with_account);
  const kept = info.tenants.filter((t) => !t.deleted_with_account);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const result = await api<{ redirect: string }>("/account", { method: "DELETE", body: { confirm } });
      window.location.assign(result.redirect);
    });
  };

  return (
    <form className="card stack danger-zone" onSubmit={submit}>
      <div>
        <h2>Konto und Daten löschen</h2>
        <p className="muted small" style={{ marginTop: 4 }}>
          Löscht dein Konto in Inbound Lab sofort und endgültig, dazu deine Mitgliedschaften und jede Sandbox,
          in der du der einzige Admin bist – mit allen Vorgängen, Anwendungsfällen, Zielsystemen, Schlüsseln und
          Datensätzen im Demo-Zielsystem. Einträge im Protokoll anderer Mandanten bleiben ohne deinen Namen erhalten.
        </p>
      </div>
      {removed.length > 0 && (
        <div className="small">
          <b>Wird gelöscht:</b> {removed.map((t) => t.name).join(", ")}
        </div>
      )}
      {kept.length > 0 && (
        <div className="small">
          <b>Bleibt bestehen</b> (du wirst nur entfernt): {kept.map((t) => `${t.name} (${ROLE_LABEL[t.role]})`).join(", ")}
        </div>
      )}
      {info.user.provider !== "password" && (
        <p className="muted small">
          Dein RAUM5-Konto selbst (Anmeldung, auch für andere RAUM5-Dienste) bleibt bestehen. Du kannst es in der{" "}
          <a href={info.keycloak_account_url} rel="noopener">Kontoverwaltung</a> löschen.
        </p>
      )}
      <label className="field">
        Zum Bestätigen „{info.confirm_word}“ eingeben
        <input value={confirm} onChange={(e) => setConfirm(e.target.value)} autoComplete="off" />
      </label>
      <Alert>{error}</Alert>
      <div className="row end">
        <button className="btn danger" type="submit" disabled={busy || confirm !== info.confirm_word}>
          {busy ? "Lösche …" : "Konto und Daten löschen"}
        </button>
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

