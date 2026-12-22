import { useState, type FormEvent } from "react";
import { formatDate, get, patch, post, type Mailbox, type ModelInfo, type UseCase } from "../api";
import { Alert, Empty, Loading, Modal, PageHead, useAction, useLoad } from "../components/ui";

interface TestResult {
  ok: boolean;
  messages?: number;
  error?: string;
}

interface Loaded {
  mailboxes: Mailbox[];
  useCases: UseCase[];
  models: ModelInfo[];
}

async function loadAll(): Promise<Loaded> {
  const [mailboxes, useCases, models] = await Promise.all([
    get<Mailbox[]>("/mailboxes"),
    get<UseCase[]>("/usecases"),
    get<ModelInfo[]>("/models"),
  ]);
  return { mailboxes, useCases, models };
}

interface Form {
  name: string;
  imapHost: string;
  imapPort: string;
  username: string;
  password: string;
  folder: string;
  useCaseId: string;
  modelId: string;
  pollInterval: string;
  active: boolean;
}

function formFrom(m: Mailbox | null, useCases: UseCase[]): Form {
  const defaultUseCase = useCases.find((u) => u.active) ?? useCases[0];
  return {
    name: m?.name ?? "",
    imapHost: m?.imap_host ?? "",
    imapPort: String(m?.imap_port ?? 993),
    username: m?.username ?? "",
    password: "",
    folder: m?.folder ?? "INBOX",
    useCaseId: String(m?.use_case_id ?? defaultUseCase?.id ?? ""),
    modelId: m?.model_id ?? "",
    pollInterval: String(m?.poll_interval_seconds ?? 60),
    active: m?.active ?? true,
  };
}

export default function Mailboxes() {
  const load = useLoad(loadAll, []);
  const testRun = useAction();
  const [editing, setEditing] = useState<Mailbox | "new" | null>(null);
  const [testing, setTesting] = useState<{ name: string; result: TestResult } | null>(null);

  const useCaseName = (id: number) => load.data?.useCases.find((u) => u.id === id)?.name ?? `#${id}`;

  const runTest = async (m: Mailbox) => {
    const result = await testRun.run(() => post<TestResult>(`/mailboxes/${m.id}/test`, {}));
    if (result) setTesting({ name: m.name, result });
  };

  return (
    <>
      <PageHead
        title="Postfächer"
        sub="IMAP-Postfächer, aus denen neue Mails abgeholt werden. Jedes Postfach gehört zu einem Use-Case."
      >
        <button className="btn" disabled={!load.data} onClick={() => setEditing("new")}>Neues Postfach</button>
      </PageHead>

      <Alert>{load.error}</Alert>
      <Alert>{testRun.error}</Alert>
      {load.loading && !load.data && <Loading />}
      {load.data && load.data.mailboxes.length === 0 && <div className="card"><Empty title="Noch kein Postfach">Verbinde ein IMAP-Postfach, dann werden neue Mails von allein ausgewertet.</Empty></div>}

      {load.data && load.data.mailboxes.length > 0 && (
        <div className="card flat">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Server</th>
                <th>Benutzer</th>
                <th>Ordner</th>
                <th>Use-Case</th>
                <th>Intervall (s)</th>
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
                  <td className="small">{m.imap_host}:{m.imap_port}</td>
                  <td className="small">{m.username}</td>
                  <td className="small">{m.folder}</td>
                  <td className="small">{useCaseName(m.use_case_id)}</td>
                  <td className="small">{m.poll_interval_seconds}</td>
                  <td className="small">{formatDate(m.last_polled_at)}</td>
                  <td>
                    {m.last_error ? (
                      <span className="badge err" title={m.last_error}><span className="dot" />Fehler</span>
                    ) : m.last_polled_at ? (
                      <span className="badge ok"><span className="dot" />ok</span>
                    ) : (
                      <span className="faint">–</span>
                    )}
                  </td>
                  <td><span className={`badge ${m.active ? "ok" : ""}`}>{m.active ? "Ja" : "Nein"}</span></td>
                  <td>
                    <div className="row">
                      <button className="btn ghost small" disabled={testRun.busy} onClick={() => void runTest(m)}>
                        Verbindung testen
                      </button>
                      <button className="btn ghost small" onClick={() => setEditing(m)}>Bearbeiten</button>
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
          <MailboxForm
            mailbox={editing === "new" ? null : editing}
            useCases={load.data.useCases}
            models={load.data.models}
            onCancel={() => setEditing(null)}
            onDone={() => {
              setEditing(null);
              load.reload();
            }}
          />
        </Modal>
      )}

      {testing && (
        <Modal title={`Verbindung: ${testing.name}`} onClose={() => setTesting(null)}>
          {testing.result.ok ? (
            <Alert kind="ok">
              Anmeldung erfolgreich. Der Ordner enthält {testing.result.messages ?? 0} Nachrichten.
            </Alert>
          ) : (
            <Alert>{`Verbindung fehlgeschlagen: ${testing.result.error ?? "unbekannter Fehler"}`}</Alert>
          )}
        </Modal>
      )}
    </>
  );
}

function MailboxForm({ mailbox, useCases, models, onDone, onCancel }: {
  mailbox: Mailbox | null;
  useCases: UseCase[];
  models: ModelInfo[];
  onDone: () => void;
  onCancel: () => void;
}) {
  const [form, setForm] = useState<Form>(() => formFrom(mailbox, useCases));
  const save = useAction();
  const hasPassword = !!mailbox?.password_set;

  const set = (patchForm: Partial<Form>) => setForm((f) => ({ ...f, ...patchForm }));

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const body = {
      name: form.name.trim(),
      imap_host: form.imapHost.trim(),
      imap_port: Number(form.imapPort),
      username: form.username.trim(),
      folder: form.folder.trim() || "INBOX",
      use_case_id: Number(form.useCaseId),
      // Edit: leerer String setzt das Modell zurück auf den Standard (PATCH ignoriert null).
      model_id: form.modelId || (mailbox ? "" : null),
      active: form.active,
      poll_interval_seconds: Number(form.pollInterval),
    };
    const result = await save.run(() => {
      if (mailbox) {
        return patch<Mailbox>(`/mailboxes/${mailbox.id}`, form.password ? { ...body, password: form.password } : body);
      }
      return post<Mailbox>("/mailboxes", { ...body, password: form.password });
    });
    if (result) onDone();
  };

  return (
    <form className="stack" onSubmit={submit}>
      <label className="field">
        Name
        <input value={form.name} minLength={2} required onChange={(e) => set({ name: e.target.value })} />
      </label>

      <div className="grid2">
        <label className="field">
          IMAP-Server
          <input value={form.imapHost} required placeholder="imap.example.com" onChange={(e) => set({ imapHost: e.target.value })} />
        </label>
        <label className="field">
          Port
          <input
            type="number"
            min={1}
            max={65535}
            required
            value={form.imapPort}
            onChange={(e) => set({ imapPort: e.target.value })}
          />
        </label>
      </div>

      <div className="grid2">
        <label className="field">
          Benutzername
          <input autoComplete="off" value={form.username} required onChange={(e) => set({ username: e.target.value })} />
        </label>
        <label className="field">
          Passwort
          <input
            type="password"
            autoComplete="new-password"
            value={form.password}
            required={!mailbox}
            placeholder={hasPassword ? "gesetzt – leer lassen zum Behalten" : ""}
            onChange={(e) => set({ password: e.target.value })}
          />
        </label>
      </div>

      <div className="grid2">
        <label className="field">
          Ordner
          <input value={form.folder} placeholder="INBOX" onChange={(e) => set({ folder: e.target.value })} />
        </label>
        <label className="field">
          Abrufintervall (Sekunden)
          <input
            type="number"
            min={15}
            max={3600}
            required
            value={form.pollInterval}
            onChange={(e) => set({ pollInterval: e.target.value })}
          />
          <span className="hint">15 bis 3600</span>
        </label>
      </div>

      <div className="grid2">
        <label className="field">
          Use-Case
          <select required value={form.useCaseId} onChange={(e) => set({ useCaseId: e.target.value })}>
            {useCases.map((u) => (
              <option key={u.id} value={u.id}>{u.name}{u.active ? "" : " (inaktiv)"}</option>
            ))}
          </select>
        </label>
        <label className="field">
          Modell
          <select value={form.modelId} onChange={(e) => set({ modelId: e.target.value })}>
            <option value="">Standard des Use-Cases</option>
            {models.map((m) => (
              <option key={m.model_id} value={m.model_id}>
                {m.display_name}{m.experimental ? " (experimentell)" : ""}
              </option>
            ))}
          </select>
        </label>
      </div>

      <label className="check">
        <input type="checkbox" checked={form.active} onChange={(e) => set({ active: e.target.checked })} />
        Aktiv
      </label>

      <Alert>{save.error}</Alert>
      <div className="row end">
        <button type="button" className="btn ghost" onClick={onCancel}>Abbrechen</button>
        <button type="submit" className="btn" disabled={save.busy}>{save.busy ? "Speichere …" : "Speichern"}</button>
      </div>
    </form>
  );
}
