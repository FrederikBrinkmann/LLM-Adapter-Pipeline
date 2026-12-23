import { useState } from "react";
import { Link } from "react-router-dom";
import { api, del, formatDate, get, patch, post, type Health, type Limits, type ModelInfo, type Tenant } from "../api";
import { useAuth } from "../auth";
import { AsyncButton, useAsyncSubmit } from "../components/motion";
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
          <ModelLocationCard key={`ort-${tenant.id}`} tenant={tenant} />
          <SenderDeletionCard key={`rechte-${tenant.id}`} />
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
  const action = useAction();
  const { error, run } = action;

  const submit = async () => {
    const done = await run(async () => {
      await patch("/tenant/settings", { sender_name: senderName.trim(), signature });
      await reload();
      return true;
    });
    if (done) toast("Absender gespeichert.");
  };
  const submitting = useAsyncSubmit(submit, action);

  return (
    <form className="card stack" aria-labelledby="sender-title" onSubmit={submitting.onSubmit}>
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
        <AsyncButton type="submit" control={submitting.control} action={action} pendingLabel="Wird gespeichert …" successLabel="Gespeichert">Speichern</AsyncButton>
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
  const action = useAction();
  const { error, setError, run } = action;

  const submit = async () => {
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
  const submitting = useAsyncSubmit(submit, action);

  return (
    <form className="card stack" aria-labelledby="spam-title" onSubmit={submitting.onSubmit}>
      <div>
        <h2 id="spam-title">Spamfilter und Links</h2>
        <p className="muted small" style={{ marginTop: 4 }}>
          Spam wird vor dem Sprachmodell aussortiert und landet unter Posteingang → Spam. Im Postfach selbst wird nichts verschoben oder gelöscht.
        </p>
      </div>
      <label className="check">
        <input type="checkbox" className="switch" checked={enabled} onChange={(e) => setEnabled(e.target.checked)} />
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
        <AsyncButton type="submit" control={submitting.control} action={action} pendingLabel="Wird gespeichert …" successLabel="Gespeichert">Speichern</AsyncButton>
      </div>
    </form>
  );
}

/** Ort der Verarbeitung: externe Sprachmodelle nur nach Freigabe je Modell, Berufsgeheimnisträger nur lokal. */
function ModelLocationCard({ tenant }: { tenant: Tenant }) {
  const { reload } = useAuth();
  const confirm = useConfirm();
  const toast = useToast();
  const action = useAction();
  const { busy, error, run } = action;
  const { data: models } = useLoad(() => get<ModelInfo[]>("/models"), [tenant.id]);
  const optIns = tenant.settings.model_opt_ins ?? {};
  const secrecy = tenant.settings.professional_secrecy === true;
  const external = (models ?? []).filter((m) => m.external);

  const optIn = async (m: ModelInfo) => {
    if (!(await confirm({
      title: `${m.display_name} freigeben?`,
      message: <><p>{m.opt_in_text}</p><p className="small muted">Die Freigabe wird mit deinem Namen, dem Zeitpunkt und diesem Text im Protokoll festgehalten.</p></>,
      confirmLabel: "Bestätigen und freigeben", danger: true,
    }))) return;
    if (await run(async () => { await post(`/tenant/model-opt-ins/${encodeURIComponent(m.model_id)}`, { acknowledged: true }); await reload(); return true; })) {
      toast(`${m.display_name} freigegeben.`);
    }
  };
  const withdraw = async (m: ModelInfo) => {
    if (await run(async () => { await del(`/tenant/model-opt-ins/${encodeURIComponent(m.model_id)}`); await reload(); return true; })) {
      toast(`Freigabe für ${m.display_name} zurückgenommen.`);
    }
  };
  const setFlag = async (key: "professional_secrecy" | "ai_header" | "ai_footer", value: boolean) => {
    if (key === "professional_secrecy" && value && !(await confirm({
      title: "Als Berufsgeheimnisträger einstellen?",
      message: "Dann nutzt Inbound Lab nur Sprachmodelle auf dem eigenen Server. Freigaben externer Modelle ruhen, solange die Einstellung gilt.",
      confirmLabel: "Einstellen",
    }))) return;
    if (await run(async () => { await patch("/tenant/settings", { [key]: value }); await reload(); return true; })) toast("Gespeichert.");
  };

  return (
    <section className="card stack" aria-labelledby="ort-title">
      <div>
        <h2 id="ort-title">Ort der Verarbeitung und KI-Kennzeichnung</h2>
        <p className="muted small" style={{ marginTop: 4 }}>
          Standard: nur Sprachmodelle auf dem eigenen Server. Externe Modelle (auch in der EU) erst nach Freigabe je Modell.
        </p>
      </div>
      <label className="check">
        <input type="checkbox" className="switch" checked={secrecy} disabled={busy} onChange={(e) => void setFlag("professional_secrecy", e.target.checked)} />
        <span>Berufsgeheimnisträger (§ 203 StGB) <span className="small muted">– nur lokale Modelle, keine Freigaben möglich</span></span>
      </label>
      {external.length > 0 && (
        <ul className="plain stack tight" aria-label="Externe Sprachmodelle">
          {external.map((m) => {
            const granted = optIns[m.model_id];
            return (
              <li key={m.model_id} className="row between">
                <span>
                  {m.display_name} <span className="small muted">({m.location_note})</span>
                  {m.test_data_only && <span className="badge warn">nur Testdaten</span>}
                  {granted && <span className="badge ok">freigegeben {formatDate(granted.at)}</span>}
                </span>
                {granted
                  ? <AsyncButton className="btn ghost small" action={action} onClick={() => withdraw(m)} pendingLabel="Wird zurückgenommen …" successLabel="Zurückgenommen">Freigabe zurücknehmen</AsyncButton>
                  : <AsyncButton className="btn small" action={action} onClick={() => optIn(m)} disabled={secrecy} pendingLabel="Wird freigegeben …" successLabel="Freigegeben">Freigeben …</AsyncButton>}
              </li>
            );
          })}
        </ul>
      )}
      <label className="check">
        <input type="checkbox" className="switch" checked={tenant.settings.ai_header !== false} disabled={busy} onChange={(e) => void setFlag("ai_header", e.target.checked)} />
        <span>KI-Entwürfe beim Versand maschinenlesbar kennzeichnen <span className="small muted">(Header, empfohlen)</span></span>
      </label>
      <label className="check">
        <input type="checkbox" className="switch" checked={tenant.settings.ai_footer === true} disabled={busy} onChange={(e) => void setFlag("ai_footer", e.target.checked)} />
        <span>Sichtbare Zeile „Mit KI-Unterstützung erstellt“ unter KI-Entwürfen</span>
      </label>
      <Alert>{error}</Alert>
    </section>
  );
}

/** Betroffenenrechte: alle Vorgänge eines Absenders oder einer Domain löschen (POST /jobs/delete-by-sender). */
function SenderDeletionCard() {
  const confirm = useConfirm();
  const toast = useToast();
  const action = useAction();
  const { error, setError, run } = action;
  const [sender, setSender] = useState("");

  const submit = async () => {
    const value = sender.trim().toLowerCase();
    if (!/^(@?[a-z0-9.-]+\.[a-z]{2,}|[^@\s]+@[a-z0-9.-]+\.[a-z]{2,})$/.test(value)) {
      setError("Bitte eine E-Mail-Adresse oder Domain angeben, z. B. kim@example.org oder @example.org.");
      return;
    }
    if (!(await confirm({
      title: `Alle Daten von „${value}“ löschen?`,
      message: "Alle Vorgänge dieses Absenders (bei einer Domain: aller Absender der Domain) werden mit Mail-Text, Ergebnissen und Prüfungen sofort gelöscht. Das Protokoll hält nur Anzahl und Zeitpunkt fest.",
      confirmLabel: "Endgültig löschen", danger: true,
    }))) return;
    const result = await run(() => post<{ deleted: number }>("/jobs/delete-by-sender", { sender: value, confirm: true }));
    if (result) {
      toast(result.deleted === 1 ? "1 Vorgang gelöscht." : `${result.deleted} Vorgänge gelöscht.`);
      setSender("");
      window.dispatchEvent(new Event("jobs-changed"));
    }
  };
  const submitting = useAsyncSubmit(submit, action);

  return (
    <form className="card stack" aria-labelledby="rechte-title" onSubmit={submitting.onSubmit}>
      <div>
        <h2 id="rechte-title">Daten eines Absenders löschen</h2>
        <p className="muted small" style={{ marginTop: 4 }}>Für Löschanfragen nach Art. 17 DSGVO: entfernt alle Vorgänge einer Adresse oder Domain aus diesem Mandanten.</p>
      </div>
      <Field label="E-Mail-Adresse oder Domain">
        <input value={sender} placeholder="kim@example.org oder @example.org" onChange={(e) => setSender(e.target.value)} />
      </Field>
      <Alert>{error}</Alert>
      <div className="row end"><AsyncButton className="btn danger" type="submit" control={submitting.control} action={action} disabled={!sender.trim()} pendingLabel="Wird gelöscht …" successLabel="Gelöscht">Löschen …</AsyncButton></div>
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
      {!data ? !error && <Loading what="Einstellungen" lines={4} /> : (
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
      {!data ? !error && <Loading what="Einstellungen" lines={4} /> : (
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
                  {m.allowed === false && <span className="badge">nicht freigegeben</span>}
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
  const action = useAction();
  const { error, run } = action;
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
        <AsyncButton className="btn danger" action={action} onClick={clear} pendingLabel="Wird gelöscht …" successLabel="Geleert">Datensätze löschen</AsyncButton>
      </div>
    </section>
  );
}
