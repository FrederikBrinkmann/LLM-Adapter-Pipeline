import { useState, type FormEvent } from "react";
import { appUrl, del, formatDate, get, post, type ApiKey, type UseCase } from "../api";
import { useAuth } from "../auth";
import { SkeletonTable } from "../components/motion";
import { AsyncButton, useAsyncSubmit } from "../components/motion";
import { Alert, CopyButton, Empty, Field, Loading, Modal, PageHead, useAction, useConfirm, useLoad, useToast } from "../components/ui";

// POST /api-keys liefert den Klartext einmalig im Feld "key". Er lebt nur im Zustand des Dialogs
// und ist nach dem Schließen weg; die Liste zeigt nur das Präfix.
type CreatedKey = ApiKey & { key: string };
const NAME_MIN = 2;
const NAME_MAX = 80;

/** Deutsche Meldung statt der Browser-Validierung (deren Sprache hängt vom Browser ab). */
export function validateKeyName(name: string): string | null {
  const value = name.trim();
  if (!value) return "Bitte gib dem Key einen Namen, z. B. das System, das ihn nutzt.";
  if (value.length < NAME_MIN) return `Der Name braucht mindestens ${NAME_MIN} Zeichen.`;
  if (value.length > NAME_MAX) return `Der Name darf höchstens ${NAME_MAX} Zeichen haben.`;
  return null;
}

export default function ApiKeys() {
  const { tenant } = useAuth();
  const { data: keys, error, loading, reload } = useLoad(() => get<ApiKey[]>("/api-keys"), [tenant?.id]);
  const { error: actionError, run } = useAction();
  const confirm = useConfirm();
  const toast = useToast();
  const [creating, setCreating] = useState(false);

  const revoke = async (key: ApiKey) => {
    const ok = await confirm({
      title: "API-Key widerrufen?",
      message: <>Systeme, die „{key.name}“ nutzen, können danach keine Mails mehr einliefern. Das lässt sich nicht rückgängig machen.</>,
      confirmLabel: "Widerrufen",
      danger: true,
    });
    if (!ok) return;
    const done = await run(async () => {
      await del(`/api-keys/${key.id}`);
      await reload();
      return true;
    });
    if (done) toast(`API-Key „${key.name}“ widerrufen.`);
  };

  const active = keys?.filter((k) => !k.revoked_at).length ?? 0;

  return (
    <>
      <PageHead title="API-Keys" sub="Damit liefern andere Systeme Mails direkt über die Schnittstelle ein, ohne Postfach.">
        <button className="btn" onClick={() => setCreating(true)}>Neuer API-Key</button>
      </PageHead>

      <Alert>{error}</Alert>
      <Alert>{actionError}</Alert>
      {loading && !keys && <Loading what="API-Keys" skeleton={<SkeletonTable rows={3} cols={4} />} />}

      {keys && keys.length === 0 && (
        <div className="card">
          <Empty title="Noch kein API-Key" action={<button className="btn" onClick={() => setCreating(true)}>Ersten API-Key anlegen</button>}>
            Mit einem Key können andere Systeme Mails direkt einliefern.
          </Empty>
        </div>
      )}
      {keys && keys.length > 0 && (
        <div className="card flat">
          <table>
            <caption className="sr-only">API-Keys, {active} aktiv</caption>
            <thead>
              <tr><th>Name</th><th>Beginnt mit</th><th>Erstellt</th><th>Zuletzt benutzt</th><th>Status</th><th><span className="sr-only">Aktionen</span></th></tr>
            </thead>
            <tbody>
              {keys.map((k) => (
                <tr key={k.id}>
                  <td>{k.name}</td>
                  <td><span className="mono">{`${k.prefix}…`}</span></td>
                  <td>{formatDate(k.created_at)}</td>
                  <td>{k.last_used_at ? formatDate(k.last_used_at) : <span className="faint">noch nie</span>}</td>
                  <td>
                    {k.revoked_at
                      ? <span className="badge err" title={`widerrufen ${formatDate(k.revoked_at)}`}>widerrufen</span>
                      : <span className="badge ok">aktiv</span>}
                  </td>
                  <td style={{ textAlign: "right" }}>
                    {!k.revoked_at && (
                      <button className="btn danger small" aria-label={`API-Key „${k.name}“ widerrufen`} onClick={() => void revoke(k)}>Widerrufen</button>
                    )}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {creating && <CreateKeyModal onClose={() => setCreating(false)} onCreated={() => void reload()} />}
    </>
  );
}

function CreateKeyModal({ onClose, onCreated }: { onClose: () => void; onCreated: () => void }) {
  const [name, setName] = useState("");
  const [nameError, setNameError] = useState<string | null>(null);
  const [created, setCreated] = useState<CreatedKey | null>(null);
  const [saved, setSaved] = useState(false);
  const action = useAction();
  const { error, run } = action;
  const confirm = useConfirm();
  const { data: useCases } = useLoad(() => get<UseCase[]>("/usecases").catch(() => [] as UseCase[]), []);

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const problem = validateKeyName(name);
    setNameError(problem);
    if (problem) return;
    return run(async () => {
      const result = await post<CreatedKey>("/api-keys", { name: name.trim() });
      setCreated(result);
      onCreated();
    });
  };
  const submitting = useAsyncSubmit(submit, action);

  if (!created) {
    return (
      <Modal title="Neuer API-Key" onClose={onClose} closeLabel="Abbrechen">
        <form className="stack" noValidate onSubmit={submitting.onSubmit}>
          <Field label="Name" hint="Woran du den Key später erkennst, z. B. „Mailserver Kundenservice“." error={nameError}>
            <input value={name} onChange={(e) => { setName(e.target.value); setNameError(null); }} maxLength={NAME_MAX} autoFocus />
          </Field>
          <Alert>{error}</Alert>
          <div className="row end">
            <button type="button" className="btn ghost" onClick={onClose}>Abbrechen</button>
            <AsyncButton className="btn" type="submit" control={submitting.control} action={action} pendingLabel="Wird erzeugt …" successLabel="Erzeugt">Key erzeugen</AsyncButton>
          </div>
        </form>
      </Modal>
    );
  }

  // Wer den Dialog schließt, ohne den Key gesichert zu haben, bekommt eine Rückfrage
  const close = async () => {
    if (!saved && !(await confirm({
      title: "Key wirklich nicht gespeichert?",
      message: "Der Key wird nach dem Schließen nie wieder angezeigt. Ohne ihn musst du einen neuen erzeugen.",
      confirmLabel: "Trotzdem schließen",
      cancelLabel: "Zurück zum Key",
    }))) return;
    onClose();
  };

  const slug = useCases?.find((u) => u.active)?.slug ?? "kuerzel-des-anwendungsfalls";
  const endpoint = `${window.location.origin}${appUrl("api/ingest")}`;
  const curl = `curl -X POST ${endpoint} \\
  -H "X-API-Key: ${created.key}" -H "Content-Type: application/json" \\
  -d '{"use_case": "${slug}", "subject": "Test", "text": "Hallo ..."}'`;

  return (
    <Modal title={`API-Key „${created.name}“ erzeugt`} onClose={() => void close()} wide>
      <Alert kind="warn">Kopiere den Key jetzt und bewahre ihn sicher auf. Er wird nur dieses eine Mal angezeigt.</Alert>
      <div className="stack tight">
        <span className="small muted" id="new-key-label">Dein neuer API-Key</span>
        <div className="row" style={{ flexWrap: "nowrap", alignItems: "stretch" }}>
          <code className="secret" aria-labelledby="new-key-label" data-testid="api-key-secret">{created.key}</code>
          <CopyButton value={created.key} label="Key kopieren" className="btn ghost" />
        </div>
      </div>
      <details>
        <summary className="small" style={{ cursor: "pointer" }}>Beispiel: Mail mit curl einliefern</summary>
        <pre className="json" style={{ marginTop: 8 }}>{curl}</pre>
      </details>
      <label className="check">
        <input type="checkbox" checked={saved} onChange={(e) => setSaved(e.target.checked)} />
        Ich habe den Key sicher gespeichert.
      </label>
      <div className="row end">
        <button className="btn" disabled={!saved} onClick={onClose}>Fertig</button>
      </div>
    </Modal>
  );
}
