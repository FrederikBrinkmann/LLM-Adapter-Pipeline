import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";
import { api, get, patch, type Health, type Limits, type ModelInfo, type Tenant } from "../api";
import { useAuth } from "../auth";
import { Alert, Empty, Field, Loading, PageHead, useAction, useConfirm, useLoad, useToast } from "../components/ui";

const LIMIT_LABEL: Record<string, string> = {
  max_use_cases: "Anwendungsfälle",
  max_mailboxes: "Postfächer",
  max_connectors: "Zielsysteme",
  max_members: "Mitglieder",
  max_pending_invites: "Offene Einladungen",
  max_api_keys: "API-Keys",
  max_jobs_per_day: "Vorgänge heute",
};

export default function Settings() {
  const { tenant } = useAuth();
  return (
    <>
      <PageHead title="Einstellungen" sub={tenant ? `Für „${tenant.name}“.` : undefined} />
      {!tenant ? <div className="card"><Empty>Kein Mandant gewählt.</Empty></div> : (
        <div className="grid2">
          <SenderCard key={`sender-${tenant.id}`} tenant={tenant} />
          <SpamCard key={`spam-${tenant.id}`} tenant={tenant} />
          <LimitsCard key={`limits-${tenant.id}`} />
          <TenantCard tenant={tenant} />
          <SystemCard />
          <DemoDataCard key={`demo-${tenant.id}`} tenant={tenant} />
        </div>
      )}
    </>
  );
}

function SenderCard({ tenant }: { tenant: Tenant }) {
  const { reload } = useAuth();
  const toast = useToast();
  const [senderName, setSenderName] = useState(tenant.settings.sender_name ?? "");
  const [signature, setSignature] = useState(tenant.settings.signature ?? "");
  const { busy, error, run } = useAction();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const done = await run(async () => {
      await patch("/tenant/settings", { sender_name: senderName.trim(), signature });
      await reload();
      return true;
    });
    if (done) toast("Absender gespeichert.");
  };

  return (
    <form className="card stack" aria-labelledby="sender-title" onSubmit={(e) => void submit(e)}>
      <div>
        <h2 id="sender-title">Absender für Nachfragen</h2>
        <p className="muted small" style={{ marginTop: 4 }}>
          Name und Signatur, mit denen Rückfragen an Kunden versendet werden. Ein Anwendungsfall kann eigene Werte haben.
        </p>
      </div>
      <Field label="Absendername">
        <input value={senderName} maxLength={2000} onChange={(e) => setSenderName(e.target.value)} />
      </Field>
      <Field label="Signatur">
        <textarea rows={5} value={signature} maxLength={2000} onChange={(e) => setSignature(e.target.value)} />
      </Field>
      <Alert>{error}</Alert>
      <div className="row end">
        <button className="btn" type="submit" disabled={busy}>{busy ? "Speichere …" : "Speichern"}</button>
      </div>
    </form>
  );
}

/** Spamfilter und erlaubte Link-Domains für ausgehende Antworten (nur Admins können speichern). */
function SpamCard({ tenant }: { tenant: Tenant }) {
  const { reload } = useAuth();
  const toast = useToast();
  const current = tenant.settings.spam_filter;
  const [enabled, setEnabled] = useState(current?.enabled ?? true);
  const [threshold, setThreshold] = useState(String(current?.threshold ?? 70));
  const [suspect, setSuspect] = useState(String(current?.suspect_threshold ?? 40));
  const [allowlist, setAllowlist] = useState((tenant.settings.url_allowlist ?? []).join("\n"));
  const { busy, error, setError, run } = useAction();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const spam = Number(threshold);
    const maybe = Number(suspect);
    if (!Number.isInteger(spam) || !Number.isInteger(maybe) || spam < 10 || spam > 100 || maybe < 5 || maybe > 100) {
      setError("Spam-Schwelle 10 bis 100, Verdachts-Schwelle 5 bis 100 (ganze Zahlen).");
      return;
    }
    if (maybe > spam) { setError("Die Verdachts-Schwelle muss unter der Spam-Schwelle liegen."); return; }
    const done = await run(async () => {
      await patch("/tenant/settings", {
        spam_filter: { enabled, threshold: spam, suspect_threshold: maybe },
        url_allowlist: allowlist.split(/[\n,]/).map((s) => s.trim()).filter(Boolean),
      });
      await reload();
      return true;
    });
    if (done) toast("Spamfilter gespeichert.");
  };

  return (
    <form className="card stack" aria-labelledby="spam-title" onSubmit={(e) => void submit(e)}>
      <div>
        <h2 id="spam-title">Spamfilter und Links</h2>
        <p className="muted small" style={{ marginTop: 4 }}>
          Spam wird vor dem Sprachmodell aussortiert und landet unter Posteingang → Spam. Im Postfach selbst wird nichts verschoben oder gelöscht.
        </p>
      </div>
      <label className="check">
        <input type="checkbox" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
        Spamfilter aktiv
      </label>
      <div className="grid2">
        <Field label="Spam ab Punkten" hint="Standard 70">
          <input type="number" min={10} max={100} value={threshold} disabled={!enabled} onChange={(e) => setThreshold(e.target.value)} />
        </Field>
        <Field label="Verdacht ab Punkten" hint="Standard 40: wird verarbeitet, aber zur Prüfung vorgelegt">
          <input type="number" min={5} max={100} value={suspect} disabled={!enabled} onChange={(e) => setSuspect(e.target.value)} />
        </Field>
      </div>
      <Field label="Erlaubte Link-Domains in Antworten" hint="Eine Domain je Zeile, z. B. kunde-ag.example. Andere Links in ausgehenden Mails werden gesperrt.">
        <textarea rows={3} value={allowlist} onChange={(e) => setAllowlist(e.target.value)} />
      </Field>
      <Alert>{error}</Alert>
      <div className="row end">
        <button className="btn" type="submit" disabled={busy}>{busy ? "Speichere …" : "Speichern"}</button>
      </div>
    </form>
  );
}

/** Grenzen des Mandanten (GET /tenant/limits): was schon belegt ist. */
function LimitsCard() {
  const { data, error } = useLoad(() => get<Limits>("/tenant/limits"), []);
  return (
    <section className="card stack" aria-labelledby="limits-title">
      <div>
        <h2 id="limits-title">Grenzen und Verbrauch</h2>
        <p className="muted small" style={{ marginTop: 4 }}>Mehr Platz? Sprich uns an, die Grenzen lassen sich je Mandant anheben.</p>
      </div>
      <Alert>{error}</Alert>
      {!data ? !error && <Loading /> : (
        <ul className="limits">
          {Object.entries(data).map(([name, { used, limit }]) => {
            const full = used >= limit;
            const label = LIMIT_LABEL[name] ?? name;
            return (
              <li key={name}>
                <span className="row between">
                  <span id={`limit-${name}`}>{label}</span>
                  <span className={`num small ${full ? "limit-full" : "muted"}`}>{used} von {limit}{full ? " – ausgeschöpft" : ""}</span>
                </span>
                <meter min={0} max={limit} low={limit * 0.75} high={limit * 0.9} optimum={0} value={Math.min(used, limit)} aria-labelledby={`limit-${name}`} />
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}

function TenantCard({ tenant }: { tenant: Tenant }) {
  return (
    <section className="card stack" aria-labelledby="tenant-title">
      <h2 id="tenant-title">Mandant</h2>
      <dl className="kv" style={{ margin: 0 }}>
        <dt>Name</dt>
        <dd>{tenant.name}</dd>
        <dt>Kürzel</dt>
        <dd className="mono">{tenant.slug}</dd>
        <dt>Art</dt>
        <dd>{tenant.is_sandbox ? "Eigene Sandbox" : "Mandant"}</dd>
      </dl>
    </section>
  );
}

/** Version und Sprachmodelle des Servers. Welches Modell gilt, legt jeder Anwendungsfall fest. */
function SystemCard() {
  const { data, error } = useLoad(async () => {
    const [health, models] = await Promise.all([get<Health>("/health"), get<ModelInfo[]>("/models")]);
    return { health, models };
  }, []);
  return (
    <section className="card stack" aria-labelledby="system-title">
      <h2 id="system-title">System</h2>
      <Alert>{error}</Alert>
      {!data ? !error && <Loading /> : (
        <>
          <dl className="kv" style={{ margin: 0 }}>
            <dt>Status</dt>
            <dd>{data.health.status === "ok" ? <span className="badge ok"><span className="dot" />läuft</span> : <span className="badge err">{data.health.status}</span>}</dd>
            <dt>Version</dt>
            <dd className="mono">{data.health.version}</dd>
          </dl>
          <div className="stack tight">
            <h3>Verfügbare Sprachmodelle</h3>
            <ul className="plain">
              {data.models.map((m) => (
                <li key={m.model_id}>
                  {m.display_name} <span className="faint small">({m.provider})</span>
                  {m.is_default && <span className="badge te">Standard</span>}
                  {m.experimental && <span className="badge warn">experimentell</span>}
                </li>
              ))}
            </ul>
            <p className="small muted">Das Modell wählst du je <Link to="/usecases">Anwendungsfall</Link> unter „Allgemein“.</p>
          </div>
        </>
      )}
    </section>
  );
}

/** Löscht alle Datensätze des Mandanten im eingebauten Demo-Zielsystem (DELETE /demo-target/records). */
function DemoDataCard({ tenant }: { tenant: Tenant }) {
  const confirm = useConfirm();
  const toast = useToast();
  const { busy, error, run } = useAction();
  const clear = async () => {
    const ok = await confirm({
      title: "Demo-Zielsystem leeren?",
      message: "Alle Datensätze dieses Mandanten im Demo-Zielsystem werden gelöscht. Vorgänge im Posteingang bleiben erhalten.",
      confirmLabel: "Datensätze löschen",
      danger: true,
    });
    if (!ok) return;
    const result = await run(() => api<{ deleted?: number }>("/demo-target/records", { method: "DELETE", query: { tenant: tenant.slug } }));
    if (result) toast(result.deleted === undefined ? "Demo-Zielsystem geleert." : `${result.deleted} Datensätze im Demo-Zielsystem gelöscht.`);
  };
  return (
    <section className="card stack danger-zone" aria-labelledby="demo-title">
      <h2 id="demo-title">Demo-Zielsystem</h2>
      <p className="muted small">Für einen frischen Start einer Vorführung: entfernt die Datensätze, die Inbound Lab ins eingebaute Demo-System geschrieben hat.</p>
      <Alert>{error}</Alert>
      <div className="row end">
        <button className="btn danger" disabled={busy} onClick={() => void clear()}>Datensätze löschen</button>
      </div>
    </section>
  );
}
