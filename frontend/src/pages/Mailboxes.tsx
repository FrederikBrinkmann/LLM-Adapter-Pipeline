import { cloneElement, useId, useState, type ReactElement, type ReactNode } from "react";
import {
  del, formatDate, get, patch, post, tlsText,
  type AccessMode, type Mailbox, type MailboxOptions, type MailboxTest, type MailProtocol, type ModelInfo, type UseCase,
} from "../api";
import { AsyncButton, SkeletonTable, useAsyncSubmit } from "../components/motion";
import { Term } from "../components/Security";
import { Alert, Empty, Loading, Modal, PageHead, useAction, useConfirm, useLoad } from "../components/ui";
import {
  ACCESS_MODE_LABEL, ACCESS_MODES, PRESETS, PROTOCOL_LABEL, TLS_LABEL,
  locationLabel, locationWarning, validateMailbox,
  type FormErrors, type MailboxForm,
} from "../mail";

interface Loaded {
  mailboxes: Mailbox[];
  useCases: UseCase[];
  models: ModelInfo[];
  options: MailboxOptions;
}

async function loadAll(): Promise<Loaded> {
  const [mailboxes, useCases, models, options] = await Promise.all([
    get<Mailbox[]>("/mailboxes"),
    get<UseCase[]>("/usecases"),
    get<ModelInfo[]>("/models"),
    get<MailboxOptions>("/mailboxes/options"),
  ]);
  return { mailboxes, useCases, models, options };
}

const MB = 1_000_000;

function formFrom(m: Mailbox | null, useCases: UseCase[]): MailboxForm {
  const defaultUseCase = useCases.find((u) => u.active) ?? useCases[0];
  return {
    name: m?.name ?? "",
    protocol: m?.protocol ?? "imap",
    host: m?.host ?? "",
    port: String(m?.port ?? 993),
    tlsMode: m?.tls_mode ?? "ssl",
    tls13Only: m?.tls_min_version === "1.3",
    trustedAuthserv: (m?.trusted_authserv_ids ?? []).join(", "),
    username: m?.username ?? "",
    password: "", // nie vorbelegt: das Backend liefert kein Passwort
    folder: m?.folder ?? "INBOX",
    accessMode: m?.access_mode ?? "read_only",
    draftsFolder: m?.drafts_folder ?? "",
    sentFolder: m?.sent_folder ?? "",
    smtpHost: m?.smtp_host ?? "",
    smtpPort: String(m?.smtp_port ?? 465),
    smtpTlsMode: m?.smtp_tls_mode ?? "ssl",
    smtpSameLogin: !m || (!m.smtp_username && !m.smtp_password_set),
    smtpUsername: m?.smtp_username ?? "",
    smtpPassword: "",
    fromEmail: m?.from_email ?? "",
    fromName: m?.from_name ?? "",
    initialSyncDays: String(m?.initial_sync_days ?? 7),
    maxMessages: String(m?.max_messages_per_poll ?? 50),
    maxMegabytes: String(Math.max(1, Math.round((m?.max_message_bytes ?? 10 * MB) / MB))),
    pollInterval: String(m?.poll_interval_seconds ?? 60),
    useCaseId: String(m?.use_case_id ?? defaultUseCase?.id ?? ""),
    modelId: m?.model_id ?? "",
    active: m?.active ?? true,
  };
}

export default function Mailboxes() {
  const load = useLoad(loadAll, []);
  const action = useAction();
  const confirm = useConfirm();
  const [editing, setEditing] = useState<Mailbox | "new" | null>(null);
  const [testing, setTesting] = useState<{ mailbox: Mailbox; result: MailboxTest } | null>(null);

  const useCaseName = (id: number) => load.data?.useCases.find((u) => u.id === id)?.name ?? `#${id}`;

  const runTest = async (m: Mailbox) => {
    const result = await action.run(() => post<MailboxTest>(`/mailboxes/${m.id}/test`, {}));
    if (result) setTesting({ mailbox: m, result });
  };
  const remove = async (m: Mailbox) => {
    let withJobs = false;
    if (!(await confirm({
      title: `Postfach „${m.name}“ löschen?`,
      message: (
        <div className="stack tight">
          <p>Im Postfach selbst ändert sich nichts. Die Vorgänge daraus bleiben erhalten, bis ihre Frist abläuft – außer du löschst sie mit.</p>
          <label className="check"><input type="checkbox" onChange={(e) => { withJobs = e.target.checked; }} /> Vorgänge aus diesem Postfach ebenfalls löschen</label>
        </div>
      ),
      confirmLabel: "Löschen", danger: true,
    }))) return;
    if ((await action.run(() => del(`/mailboxes/${m.id}${withJobs ? "?delete_jobs=true" : ""}`))) !== undefined) load.reload();
  };

  return (
    <>
      <PageHead
        title="Postfächer"
        sub="Mail-Konten (IMAP oder POP3), aus denen neue Mails abgeholt werden. Jedes Postfach gehört zu einem Anwendungsfall."
      >
        <button className="btn" disabled={!load.data || load.data.options.enabled === false || !!load.data.options.create_blocked} onClick={() => setEditing("new")}>Neues Postfach</button>
      </PageHead>

      {load.data?.options.enabled === false && <Alert kind="info">{load.data.options.message ?? "Postfächer sind für diesen Mandanten nicht freigeschaltet."}</Alert>}
      {load.data?.options.create_blocked && <Alert kind="info">{load.data.options.create_blocked} Bestehende Postfächer laufen weiter.</Alert>}
      <Alert>{load.error}</Alert>
      <Alert>{action.error}</Alert>
      {load.loading && !load.data && <Loading what="Postfächer" skeleton={<div className="card flat"><SkeletonTable rows={2} cols={7} /></div>} />}
      {load.data && load.data.mailboxes.length === 0 && <div className="card"><Empty title="Noch kein Postfach">Verbinde ein Postfach, dann werden neue Mails von allein ausgewertet. Zu Beginn nur lesend.</Empty></div>}

      {load.data && load.data.mailboxes.length > 0 && (
        <div className="card flat overflow">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Server</th>
                <th>Benutzer</th>
                <th>Zugriff</th>
                <th>Anwendungsfall</th>
                <th>Zuletzt abgerufen</th>
                <th>Status</th>
                <th>Aktiv</th>
                <th>Aktionen</th>
              </tr>
            </thead>
            <tbody>
              {load.data.mailboxes.map((m) => (
                <tr key={m.id}>
                  <td><b>{m.name}</b></td>
                  <td className="small">
                    {PROTOCOL_LABEL[m.protocol]} {m.host}:{m.port}{m.protocol === "imap" ? `, ${m.folder}` : ""}
                    {m.tls_info?.inbound?.version && (
                      <div className="muted" title={`Zuletzt ausgehandelte Verschlüsselung: ${tlsText(m.tls_info.inbound)}`}>
                        {m.tls_info.inbound.version.replace("TLSv", "TLS ")}<Term name="TLS" label="" />
                        <div className="mono" style={{ fontSize: 11, wordBreak: "break-all" }}>{m.tls_info.inbound.cipher}</div>
                        {m.tls_info.inbound.version === "TLSv1.2" && <div className="small">zulässig bis Ende 2031 (BSI), 1.3 empfohlen</div>}
                      </div>
                    )}
                    {m.tls_min_version === "1.3" && <span className="badge ok">nur TLS 1.3</span>}
                  </td>
                  <td className="small">{m.username}</td>
                  <td><span className={`badge ${m.access_mode === "read_only" ? "" : m.access_mode === "drafts" ? "te" : "warn"}`}>{ACCESS_MODE_LABEL[m.access_mode]}</span></td>
                  <td className="small">{useCaseName(m.use_case_id)}</td>
                  <td className="small">{formatDate(m.last_polled_at)}</td>
                  <td>
                    {m.paused_for_auth ? (
                      <span className="badge err" title={m.last_error ?? ""}><span className="dot" />Pausiert</span>
                    ) : m.last_error ? (
                      <span className="badge err" title={m.last_error}><span className="dot" />Fehler</span>
                    ) : m.last_polled_at ? (
                      <span className="badge ok"><span className="dot" />ok</span>
                    ) : (
                      <span className="faint">–</span>
                    )}
                    {m.last_error && <div className="small muted">{m.last_error}</div>}
                    {m.paused_for_auth && <button className="linkbtn small" onClick={() => setEditing(m)}>Passwort neu eingeben</button>}
                  </td>
                  <td><span className={`badge ${m.active ? "ok" : ""}`}>{m.active ? "Ja" : "Nein"}</span></td>
                  <td>
                    <div className="row">
                      <AsyncButton className="btn ghost small" action={action} onClick={() => runTest(m)} pendingLabel="Wird getestet …" successLabel="Getestet">Verbindung testen</AsyncButton>
                      <button className="btn ghost small" onClick={() => setEditing(m)}>Bearbeiten</button>
                      <AsyncButton className="btn danger small" action={action} onClick={() => remove(m)} pendingLabel="Wird gelöscht …" successLabel="Gelöscht">Löschen</AsyncButton>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {editing && load.data && (
        <Modal wide title={editing === "new" ? "Neues Postfach" : "Postfach bearbeiten"} onClose={() => setEditing(null)}>
          <MailboxEditor
            mailbox={editing === "new" ? null : editing}
            useCases={load.data.useCases}
            models={load.data.models}
            allowedModes={load.data.options.access_modes}
            onCancel={() => setEditing(null)}
            onDone={() => {
              setEditing(null);
              load.reload();
            }}
          />
        </Modal>
      )}

      {testing && (
        <Modal title={`Verbindung: ${testing.mailbox.name}`} onClose={() => setTesting(null)}>
          <TestResult mailbox={testing.mailbox} result={testing.result} />
        </Modal>
      )}
    </>
  );
}

function TestResult({ mailbox, result }: { mailbox: Mailbox; result: MailboxTest }) {
  if (!result.ok) return <Alert>{`Verbindung fehlgeschlagen: ${result.error ?? "unbekannter Fehler"}`}</Alert>;
  const imap = mailbox.protocol === "imap";
  return (
    <div className="stack">
      <Alert kind="ok">
        {`Anmeldung erfolgreich, nur lesend geprüft. ${imap ? `Der Ordner „${mailbox.folder}“` : "Das Postfach"} enthält ${result.messages ?? 0} Nachrichten.`}
      </Alert>
      {result.tls && <p className="small muted">Verschlüsselung: {tlsText(result.tls)}</p>}
      {imap && (
        <dl className="kv small">
          <dt>Entwurfsordner</dt><dd>{result.drafts_folder ?? "nicht gefunden"}</dd>
          <dt>Gesendet-Ordner</dt><dd>{result.sent_folder ?? "nicht gefunden"}</dd>
        </dl>
      )}
      {imap && mailbox.access_mode !== "read_only" && !result.drafts_folder && (
        <Alert kind="warn">Kein Entwurfsordner erkannt. Trage den Namen unter „Ordner für Entwürfe“ ein.</Alert>
      )}
      {result.smtp && (result.smtp.ok
        ? <Alert kind="ok">SMTP-Anmeldung erfolgreich (nichts gesendet).{result.smtp.tls ? ` ${tlsText(result.smtp.tls)}` : ""}</Alert>
        : <Alert>{`SMTP: ${result.smtp.error ?? "fehlgeschlagen"}`}</Alert>)}
      {!!result.folders?.length && (
        <details className="small">
          <summary>Ordner im Postfach ({result.folders.length})</summary>
          <ul>{result.folders.map((f) => <li key={f}>{f}</li>)}</ul>
        </details>
      )}
    </div>
  );
}

/** Feld mit Beschriftung; Hinweis und Fehler hängen über aria-describedby am Eingabefeld, nicht am Namen. */
function Field({ label, error, hint, children }: { label: string; error?: string; hint?: ReactNode; children: ReactElement }) {
  const id = useId();
  const described = [hint ? `${id}-hint` : "", error ? `${id}-error` : ""].filter(Boolean).join(" ") || undefined;
  return (
    <div className="field-box">
      <label className="field">
        {label}
        {cloneElement(children, { "aria-describedby": described, "aria-invalid": error ? true : undefined })}
      </label>
      {hint && <span id={`${id}-hint`} className="hint">{hint}</span>}
      {error && <span id={`${id}-error`} className="field-error" role="alert">{error}</span>}
    </div>
  );
}

function MailboxEditor({ mailbox, useCases, models, allowedModes, onDone, onCancel }: {
  mailbox: Mailbox | null;
  useCases: UseCase[];
  models: ModelInfo[];
  allowedModes: AccessMode[];
  onDone: () => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState<MailboxForm>(() => formFrom(mailbox, useCases));
  const [preset, setPreset] = useState("");
  const [errors, setErrors] = useState<FormErrors>({});
  const save = useAction();
  const set = (next: Partial<MailboxForm>) => setForm((f) => ({ ...f, ...next }));
  const chosenPreset = PRESETS.find((p) => p.key === preset);

  const applyPreset = (key: string, protocol: MailProtocol = form.protocol) => {
    setPreset(key);
    const p = PRESETS.find((x) => x.key === key);
    if (!p) return;
    const inbound = protocol === "pop3" ? p.pop3 : p.imap;
    set({ protocol, host: inbound.host, port: String(inbound.port), tlsMode: inbound.tls,
          smtpHost: p.smtp.host, smtpPort: String(p.smtp.port), smtpTlsMode: p.smtp.tls });
  };
  const setProtocol = (protocol: MailProtocol) => {
    if (chosenPreset) return applyPreset(chosenPreset.key, protocol);
    const port = form.port === "993" || form.port === "995" ? (protocol === "pop3" ? "995" : "993") : form.port;
    set({ protocol, port, accessMode: protocol === "pop3" && form.accessMode === "drafts" ? "read_only" : form.accessMode });
  };

  const submit = async () => {
    const found = validateMailbox(form, mailbox ?? undefined);
    setErrors(found);
    if (Object.keys(found).length) return;
    const sending = form.accessMode === "send_with_approval";
    const body: Record<string, unknown> = {
      name: form.name.trim(),
      protocol: form.protocol,
      host: form.host.trim(),
      port: Number(form.port),
      tls_mode: form.tlsMode,
      tls_min_version: form.tls13Only ? "1.3" : "1.2",
      trusted_authserv_ids: form.trustedAuthserv.split(/[\s,;]+/).map((s) => s.trim()).filter(Boolean),
      username: form.username.trim(),
      folder: form.protocol === "imap" ? form.folder.trim() : "INBOX",
      access_mode: form.accessMode,
      drafts_folder: form.draftsFolder.trim() || null,
      sent_folder: form.sentFolder.trim() || null,
      smtp_host: sending ? form.smtpHost.trim() : form.smtpHost.trim() || null,
      smtp_port: Number(form.smtpPort) || 465,
      smtp_tls_mode: form.smtpTlsMode,
      smtp_username: form.smtpSameLogin ? null : form.smtpUsername.trim(),
      from_email: form.fromEmail.trim() || null,
      from_name: form.fromName.trim() || null,
      initial_sync_days: Number(form.initialSyncDays),
      max_messages_per_poll: Number(form.maxMessages),
      max_message_bytes: Number(form.maxMegabytes) * MB,
      poll_interval_seconds: Number(form.pollInterval),
      use_case_id: Number(form.useCaseId),
      model_id: form.modelId || null,
      active: form.active,
    };
    // Passwörter nur senden, wenn eingegeben; "" beim SMTP-Passwort heißt „wie beim Posteingang“
    if (form.password) body.password = form.password;
    if (form.smtpSameLogin) {
      if (mailbox?.smtp_password_set) body.smtp_password = "";
    } else if (form.smtpPassword) {
      body.smtp_password = form.smtpPassword;
    }
    const result = await save.run(() => (mailbox ? patch<Mailbox>(`/mailboxes/${mailbox.id}`, body) : post<Mailbox>("/mailboxes", body)));
    if (result) onDone();
  };
  const submitting = useAsyncSubmit(submit, save);

  const selectedModel = models.find((m) => m.model_id === form.modelId)
    ?? (form.modelId ? undefined : models.find((m) => m.is_default));
  const warning = locationWarning(selectedModel);
  const imap = form.protocol === "imap";

  return (
    <form className="stack" onSubmit={submitting.onSubmit} noValidate>
      {mailbox?.paused_for_auth && <Alert kind="warn">{mailbox.last_error ?? "Postfach pausiert: bitte das Passwort neu eingeben."}</Alert>}
      <div className="grid2">
        <Field label="Name" error={errors.name}>
          <input value={form.name} onChange={(e) => set({ name: e.target.value })} />
        </Field>
        <Field label="Anbieter-Vorlage" hint={chosenPreset?.hint ?? "Füllt Server und Ports aus; alles bleibt änderbar."}>
          <select value={preset} onChange={(e) => applyPreset(e.target.value)}>
            <option value="">Eigener Server</option>
            {PRESETS.map((p) => <option key={p.key} value={p.key}>{p.label}</option>)}
          </select>
        </Field>
      </div>

      <h3>Posteingang</h3>
      <div className="row" role="radiogroup" aria-label="Protokoll">
        {(["imap", "pop3"] as MailProtocol[]).map((p) => (
          <label key={p} className="check">
            <input type="radio" name="protocol" checked={form.protocol === p} onChange={() => setProtocol(p)} />
            {PROTOCOL_LABEL[p]}
          </label>
        ))}
        <span className="small muted">{imap ? "Empfohlen: liest einen Ordner, ohne etwas zu verändern." : "Nur Posteingang; Entwürfe im Postfach sind mit POP3 nicht möglich."}</span>
      </div>
      <div className="grid3">
        <Field label="Server" error={errors.host}>
          <input value={form.host} placeholder="imap.example.org" onChange={(e) => set({ host: e.target.value })} />
        </Field>
        <Field label="Port" error={errors.port}>
          <input type="number" value={form.port} onChange={(e) => set({ port: e.target.value })} />
        </Field>
        <Field label="Verschlüsselung" hint="Unverschlüsselte Verbindungen gibt es nicht.">
          <select value={form.tlsMode} onChange={(e) => set({ tlsMode: e.target.value as MailboxForm["tlsMode"] })}>
            <option value="ssl">{TLS_LABEL.ssl}</option>
            <option value="starttls">{TLS_LABEL.starttls}</option>
          </select>
        </Field>
      </div>
      <div className="grid2">
        <Field label="Benutzername" error={errors.username}>
          <input autoComplete="off" value={form.username} onChange={(e) => set({ username: e.target.value })} />
        </Field>
        <Field label="Passwort" error={errors.password} hint="Wird verschlüsselt gespeichert und nie wieder angezeigt.">
          <input
            type="password"
            autoComplete="new-password"
            value={form.password}
            placeholder={mailbox?.password_set ? "gesetzt – leer lassen zum Behalten" : ""}
            onChange={(e) => set({ password: e.target.value })}
           
          />
        </Field>
      </div>
      <label className="check">
        <input type="checkbox" checked={form.tls13Only} onChange={(e) => set({ tls13Only: e.target.checked })} />
        <span>Nur TLS 1.3 <span className="small muted">(Standard: TLS 1.2 oder neuer; ältere Server lehnen dann ab)</span></span>
      </label>
      {mailbox?.tls_info?.inbound && <p className="small muted">Zuletzt ausgehandelt: {tlsText(mailbox.tls_info.inbound)}</p>}
      <Field label="Vertrauenswürdige Mailserver-Kennung (authserv-id, optional)"
             hint="Nur wenn der eigene Mailserver Authentication-Results setzt, z. B. mx.posteo.de. Leer: nur eigene DKIM-Prüfung; SPF gilt dann als nicht prüfbar.">
        <input value={form.trustedAuthserv} placeholder="mx.example.org" onChange={(e) => set({ trustedAuthserv: e.target.value })} />
      </Field>
      {imap && (
        <Field label="Ordner" error={errors.folder}>
          <input value={form.folder} placeholder="INBOX" onChange={(e) => set({ folder: e.target.value })} />
        </Field>
      )}

      <h3>Zugriff</h3>
      <div className="stack tight" role="radiogroup" aria-label="Zugriff auf das Postfach">
        {ACCESS_MODES.map((mode) => {
          const allowed = allowedModes.includes(mode.key) || mailbox?.access_mode === mode.key;
          const disabled = !allowed || (mode.key === "drafts" && !imap);
          return (
            <label key={mode.key} className="check" style={{ alignItems: "flex-start" }}>
              <input type="radio" name="access_mode" value={mode.key} checked={form.accessMode === mode.key} disabled={disabled}
                     onChange={() => set({ accessMode: mode.key })} />
              <span>
                <b>{mode.label}</b>{!allowed && <span className="badge" style={{ marginLeft: 8 }}>in dieser Installation nicht freigeschaltet</span>}
                <br /><span className="small muted">{mode.text}</span>
              </span>
            </label>
          );
        })}
        {errors.accessMode && <span className="field-error" role="alert">{errors.accessMode}</span>}
      </div>

      {imap && form.accessMode !== "read_only" && (
        <div className="grid2">
          <Field label="Ordner für Entwürfe" hint="Leer = automatisch (Kennzeichen \Drafts), sonst z. B. Drafts oder Entwürfe">
            <input value={form.draftsFolder} onChange={(e) => set({ draftsFolder: e.target.value })} />
          </Field>
          <Field label="Ordner für Gesendetes" hint="Leer = automatisch (Kennzeichen \Sent)">
            <input value={form.sentFolder} onChange={(e) => set({ sentFolder: e.target.value })} />
          </Field>
        </div>
      )}

      {form.accessMode === "send_with_approval" && (
        <div className="stack section">
          <h3>Postausgang (SMTP)</h3>
          <div className="grid3">
            <Field label="SMTP-Server" error={errors.smtpHost}>
              <input value={form.smtpHost} onChange={(e) => set({ smtpHost: e.target.value })} />
            </Field>
            <Field label="SMTP-Port" error={errors.smtpPort}>
              <input type="number" value={form.smtpPort} onChange={(e) => set({ smtpPort: e.target.value })} />
            </Field>
            <Field label="SMTP-Verschlüsselung">
              <select value={form.smtpTlsMode} onChange={(e) => set({ smtpTlsMode: e.target.value as MailboxForm["smtpTlsMode"] })}>
                <option value="ssl">{TLS_LABEL.ssl}</option>
                <option value="starttls">{TLS_LABEL.starttls}</option>
              </select>
            </Field>
          </div>
          <label className="check">
            <input type="checkbox" checked={form.smtpSameLogin} onChange={(e) => set({ smtpSameLogin: e.target.checked })} />
            Gleiche Zugangsdaten wie beim Posteingang
          </label>
          {!form.smtpSameLogin && (
            <div className="grid2">
              <Field label="SMTP-Benutzer" error={errors.smtpUsername}>
                <input autoComplete="off" value={form.smtpUsername} onChange={(e) => set({ smtpUsername: e.target.value })} />
              </Field>
              <Field label="SMTP-Passwort" error={errors.smtpPassword}>
                <input type="password" autoComplete="new-password" value={form.smtpPassword}
                       placeholder={mailbox?.smtp_password_set ? "gesetzt – leer lassen zum Behalten" : ""}
                       onChange={(e) => set({ smtpPassword: e.target.value })} />
              </Field>
            </div>
          )}
          <div className="grid2">
            <Field label="Absenderadresse" error={errors.fromEmail}>
              <input type="email" value={form.fromEmail} placeholder="ich@posteo.de" onChange={(e) => set({ fromEmail: e.target.value })} />
            </Field>
            <Field label="Absendername">
              <input value={form.fromName} onChange={(e) => set({ fromName: e.target.value })} />
            </Field>
          </div>
        </div>
      )}

      <h3>Import</h3>
      <div className="grid2">
        <Field label="Erster Abruf: Mails der letzten … Tage" error={errors.initialSyncDays} hint="Ältere Mails werden nie übernommen.">
          <input type="number" value={form.initialSyncDays} onChange={(e) => set({ initialSyncDays: e.target.value })} />
        </Field>
        <Field label="Höchstens Mails je Abruf" error={errors.maxMessages}>
          <input type="number" value={form.maxMessages} onChange={(e) => set({ maxMessages: e.target.value })} />
        </Field>
        <Field label="Höchstgröße je Mail (MB)" error={errors.maxMegabytes} hint="Größere Mails werden übersprungen. Anhänge: nur Name, Typ und Größe, nie der Inhalt.">
          <input type="number" value={form.maxMegabytes} onChange={(e) => set({ maxMegabytes: e.target.value })} />
        </Field>
        <Field label="Abrufintervall (Sekunden)" error={errors.pollInterval} hint="15 bis 3600">
          <input type="number" value={form.pollInterval} onChange={(e) => set({ pollInterval: e.target.value })} />
        </Field>
      </div>

      <div className="grid2">
        <Field label="Anwendungsfall" error={errors.useCaseId}>
          <select value={form.useCaseId} onChange={(e) => set({ useCaseId: e.target.value })}>
            {useCases.map((u) => (
              <option key={u.id} value={u.id}>{u.name}{u.active ? "" : " (inaktiv)"}</option>
            ))}
          </select>
        </Field>
        <Field label="Modell">
          <select value={form.modelId} onChange={(e) => set({ modelId: e.target.value })}>
            <option value="">Standard des Anwendungsfalls</option>
            {models.map((m) => (
              <option key={m.model_id} value={m.model_id} disabled={m.allowed === false}>
                {m.display_name} – {locationLabel(m)}{m.experimental ? " (experimentell)" : ""}{m.allowed === false ? " (nicht freigegeben)" : ""}
              </option>
            ))}
          </select>
        </Field>
      </div>
      {warning && <Alert kind="warn">{warning}</Alert>}

      <label className="check">
        <input type="checkbox" checked={form.active} onChange={(e) => set({ active: e.target.checked })} />
        Aktiv (regelmäßig abrufen)
      </label>

      {Object.keys(errors).length > 0 && <Alert>Bitte die markierten Felder prüfen.</Alert>}
      <Alert>{save.error}</Alert>
      <div className="row end">
        <button type="button" className="btn ghost" onClick={onCancel}>Abbrechen</button>
        <AsyncButton type="submit" control={submitting.control} action={save} pendingLabel="Wird gespeichert …" successLabel="Gespeichert">Speichern</AsyncButton>
      </div>
    </form>
  );
}
