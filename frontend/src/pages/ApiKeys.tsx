import { useState, type FormEvent } from "react";
import { del, formatDate, get, post, type ApiKey } from "../api";
import { Alert, Empty, Loading, Modal, PageHead, useAction, useLoad } from "../components/ui";

// POST /api-keys liefert den Klartext einmalig im Feld "key".
type CreatedKey = ApiKey & { key: string };

export default function ApiKeys() {
  const { data: keys, error, loading, reload } = useLoad(() => get<ApiKey[]>("/api-keys"), []);
  const { error: actionError, run } = useAction();
  const [creating, setCreating] = useState(false);

  const revoke = (key: ApiKey) => {
    if (!window.confirm(`API-Key „${key.name}“ wirklich widerrufen? Systeme, die ihn nutzen, können danach keine Mails mehr einliefern.`)) return;
    void run(async () => {
      await del(`/api-keys/${key.id}`);
      await reload();
    });
  };

  return (
    <>
      <PageHead
        title="API-Keys"
        sub="Damit liefern andere Systeme Mails direkt ein, ohne Postfach."
      >
        <button className="btn" onClick={() => setCreating(true)}>Neuer Key</button>
      </PageHead>

      {error && <Alert>{error}</Alert>}
      {actionError && <Alert>{actionError}</Alert>}
      {loading && !keys && <Loading />}

      {keys && keys.length === 0 && <div className="card"><Empty title="Noch kein API-Key">Mit einem Key können andere Systeme Mails direkt einliefern.</Empty></div>}
      {keys && keys.length > 0 && (
        <div className="card flat">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Präfix</th>
                <th>Erstellt</th>
                <th>Zuletzt benutzt</th>
                <th>Status</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {keys.map((k) => (
                <tr key={k.id}>
                  <td>{k.name}</td>
                  <td><span className="mono">{`${k.prefix}…`}</span></td>
                  <td>{formatDate(k.created_at)}</td>
                  <td>{formatDate(k.last_used_at)}</td>
                  <td>
                    {k.revoked_at
                      ? <span className="badge err">widerrufen</span>
                      : <span className="badge ok">aktiv</span>}
                  </td>
                  <td style={{ textAlign: "right" }}>
                    {!k.revoked_at && (
                      <button className="btn danger small" onClick={() => revoke(k)}>Widerrufen</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {creating && (
        <CreateKeyModal
          onClose={() => setCreating(false)}
          onCreated={() => void reload()}
        />
      )}
    </>
  );
}

function CreateKeyModal({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [name, setName] = useState("");
  const [created, setCreated] = useState<CreatedKey | null>(null);
  const [copied, setCopied] = useState(false);
  const { busy, error, run } = useAction();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const result = await post<CreatedKey>("/api-keys", { name: name.trim() });
      setCreated(result);
      onCreated();
    });
  };

  const copy = async (key: string) => {
    try {
      await navigator.clipboard.writeText(key);
      setCopied(true);
    } catch {
      setCopied(false);
    }
  };

  if (!created) {
    return (
      <Modal title="Neuer API-Key" onClose={onClose}>
        <form className="stack" onSubmit={submit}>
          <label className="field">
            Name
            <input
              value={name}
              onChange={(e) => setName(e.target.value)}
              minLength={2}
              maxLength={80}
              placeholder="z. B. Mailserver Kundenservice"
              required
              autoFocus
            />
          </label>
          <Alert>{error}</Alert>
          <div className="row end">
            <button type="button" className="btn ghost" onClick={onClose}>Abbrechen</button>
            <button className="btn" type="submit" disabled={busy}>{busy ? "Erzeuge …" : "Key erzeugen"}</button>
          </div>
        </form>
      </Modal>
    );
  }

  const origin = window.location.origin;
  const curl = `curl -X POST ${origin}/api/ingest -H "X-API-Key: ${created.key}" -H "Content-Type: application/json" -d '{"use_case":"kundenservice","subject":"Test","text":"Hallo ..."}'`;

  return (
    <Modal title="API-Key erzeugt" onClose={onClose}>
      <Alert kind="warn">Der Key wird nur jetzt angezeigt.</Alert>

      <div className="stack tight">
        <span className="small muted">Key</span>
        <div className="row" style={{ flexWrap: "nowrap" }}>
          <pre className="json" style={{ flex: 1, minWidth: 0 }}>{created.key}</pre>
          <button className="btn ghost small" onClick={() => void copy(created.key)}>
            {copied ? "Kopiert" : "Kopieren"}
          </button>
        </div>
      </div>

      <div className="stack tight">
        <span className="small muted">Beispiel</span>
        <pre className="json">{curl}</pre>
      </div>

      <div className="row end">
        <button className="btn" onClick={onClose}>Fertig</button>
      </div>
    </Modal>
  );
}
