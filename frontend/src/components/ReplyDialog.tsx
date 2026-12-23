// Antwort auf eine Mail: Entwurf bearbeiten, dann je nach Modus des Postfachs als Entwurf ablegen
// oder nach ausdrücklicher Bestätigung senden. Im Modus „Nur lesen“ gibt es weder Ablage noch Versand.
import { useState } from "react";
import { post, type ReplyDraft, type ReplyOptions } from "../api";
import { ACCESS_MODE_LABEL } from "../mail";
import { AiDraftBadge, OutgoingError } from "./Security";
import { AsyncButton } from "./motion";
import { Alert, Modal, useAction } from "./ui";

interface SendResult { ok: boolean; message_id: string; sent_copy_folder: string | null; warning: string | null }
interface SaveResult { ok: boolean; folder: string; message_id: string }

export default function ReplyDialog({ jobId, options, initial, onClose }: {
  jobId: number;
  options: ReplyOptions;
  initial: ReplyDraft;
  onClose: () => void;
}) {
  const [draft, setDraft] = useState(initial);
  const [confirming, setConfirming] = useState(false);
  const [done, setDone] = useState<string | null>(null);
  const [warning, setWarning] = useState<string | null>(null);
  const [sent, setSent] = useState(false);
  const [edited, setEdited] = useState(false);
  const action = useAction();
  const mode = options.mailbox?.access_mode ?? "read_only";
  const payload = { recipient_email: draft.recipient_email, subject: draft.subject, body: draft.body, generated_by: draft.generated_by };
  const source = draft.generated_by === "vorlage" ? "der Vorlage" : `dem Sprachmodell (${draft.generated_by})`;

  const saveDraft = async () => {
    const result = await action.run(() => post<SaveResult>(`/jobs/${jobId}/reply/save-draft`, payload));
    if (result) setDone(`Entwurf im Ordner „${result.folder}“ abgelegt. Senden kannst du ihn aus deinem Mailprogramm.`);
  };
  const send = async () => {
    const result = await action.run(() => post<SendResult>(`/jobs/${jobId}/reply/send`, { ...payload, confirm: true }));
    setConfirming(false);
    if (!result) return;
    setSent(true);
    setDone(result.sent_copy_folder ? `Gesendet. Kopie im Ordner „${result.sent_copy_folder}“.` : "Gesendet.");
    setWarning(result.warning);
  };
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(`Betreff: ${draft.subject}\n\n${draft.body}`);
      setDone("Text kopiert.");
    } catch {
      action.setError("Kopieren nicht möglich; bitte den Text markieren und selbst kopieren.");
    }
  };

  return (
    <Modal title="Antwort an den Absender" onClose={onClose} wide>
      <p className="small muted">
        <AiDraftBadge generatedBy={draft.generated_by} edited={edited} sent={sent} />{" "}
        Entwurf aus {source}. Prüfe und bearbeite den Text; Platzhalter in eckigen Klammern ersetzen.
        Postfach: {options.mailbox?.name} ({ACCESS_MODE_LABEL[mode]}).
      </p>
      <label className="field">An (Absender des Vorgangs)
        <input value={draft.recipient_email ?? "keine Absenderadresse"} readOnly />
      </label>
      <label className="field">Betreff
        <input value={draft.subject} maxLength={200} disabled={sent} onChange={(e) => { setEdited(true); setDraft({ ...draft, subject: e.target.value }); }} />
      </label>
      <label className="field">Text
        <textarea rows={14} value={draft.body} maxLength={20000} disabled={sent} onChange={(e) => { setEdited(true); setDraft({ ...draft, body: e.target.value }); }} />
      </label>

      {mode === "read_only" && (
        <Alert kind="info">Dieses Postfach ist nur lesend verbunden: Inbound Lab legt nichts ab und sendet nichts. Kopiere den Text in dein Mailprogramm.</Alert>
      )}
      {options.reason && mode !== "read_only" && <Alert kind="info">{options.reason}</Alert>}
      <OutgoingError failure={action.failure} error={action.error} />
      {done && <Alert kind="ok">{done}</Alert>}
      {warning && <Alert kind="warn">{warning}</Alert>}

      {confirming ? (
        <div className="stack section" role="alertdialog" aria-label="Versand bestätigen">
          <p><b>Antwort jetzt an {draft.recipient_email} senden?</b> Das lässt sich nicht rückgängig machen.</p>
          <div className="row end">
            <button className="btn ghost" onClick={() => setConfirming(false)} disabled={action.busy}>Abbrechen</button>
            <AsyncButton className="btn primary" action={action} onClick={send} pendingLabel="Wird gesendet …" successLabel="Gesendet">Ja, jetzt senden</AsyncButton>
          </div>
        </div>
      ) : (
        <div className="row end">
          <button className="btn ghost" onClick={() => void copy()}>Text kopieren</button>
          {options.can_save_draft && !sent && (
            <AsyncButton className="btn ghost" action={action} onClick={saveDraft} disabled={!draft.body.trim()}
                         pendingLabel="Wird abgelegt …" successLabel="Abgelegt">
              Als Entwurf ins Postfach legen
            </AsyncButton>
          )}
          {options.can_send && !sent && (
            <button className="btn" onClick={() => { setDone(null); setConfirming(true); }}
                    disabled={action.busy || !draft.body.trim() || !draft.subject.trim() || !draft.recipient_email}>
              Senden …
            </button>
          )}
        </div>
      )}
    </Modal>
  );
}
