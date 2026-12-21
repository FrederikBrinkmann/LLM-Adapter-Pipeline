import { useState, type FormEvent } from "react";
import { patch, type Tenant } from "../api";
import { useAuth } from "../auth";
import { Alert, Empty, PageHead, useAction } from "../components/ui";


export default function Settings() {
  const { tenant } = useAuth();
  return (
    <>
      <PageHead title="Einstellungen" />
      <div className="grid2">
        {tenant && <SenderCard key={tenant.id} tenant={tenant} />}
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
