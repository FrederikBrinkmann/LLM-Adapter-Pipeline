import { useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { formatPercent, get, patch, post, type FieldDef, type JobDetail, type UseCase } from "../api";
import { FieldList } from "../components/FieldList";
import { MailView } from "../components/MailView";
import {
  Alert, Json, Loading, Modal, PageHead, PriorityBadge, ReasonBadges, StatusBadge, Tabs, useAction, useLoad,
} from "../components/ui";

interface Draft { subject: string; body: string; recipient_email: string | null; generated_by: string }

export default function ReviewDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { data, setData, error: loadError } = useLoad(async () => {
    const job = await get<JobDetail>(`/jobs/${id}`);
    const useCase = await get<UseCase>(`/usecases/${job.use_case_id}`);
    return { job, useCase };
  }, [id]);
  const [active, setActive] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, unknown>>({});
  const [tab, setTab] = useState<"fields" | "payload">("fields");
  const [draft, setDraft] = useState<Draft | null>(null);
  const [sent, setSent] = useState(false);
  const action = useAction();

  if (loadError) return <Alert>{loadError}</Alert>;
  if (!data) return <Loading />;
  const { job, useCase } = data;
  const config = useCase.config!;
  const result = job.result;
  const category = config.categories.find((c) => c.key === job.category);
  const defs: FieldDef[] = [...(config.common_fields ?? []), ...(category?.fields ?? [])];
  const open = job.status === "needs_review";
  const dirty = Object.keys(edits).length > 0;

  const replaceJob = (next: JobDetail | undefined) => {
    if (next) setData({ job: next, useCase });
  };
  const save = async () => {
    const next = await action.run(() => patch<JobDetail>(`/review/${job.id}`, { fields: edits }));
    if (next) { replaceJob(next); setEdits({}); }
    return next;
  };
  const approve = async () => {
    if (dirty && !(await save())) return;
    const next = await action.run(() => post<JobDetail>(`/review/${job.id}/approve`));
    if (next) navigate("/review");
  };
  const reject = async () => {
    const reason = window.prompt("Grund für die Ablehnung (optional):", "");
    if (reason === null) return;
    const next = await action.run(() => post(`/review/${job.id}/reject`, { reason }));
    if (next) navigate("/review");
  };
  const reclassify = async (key: string) => {
    if (!key || key === job.category) return;
    const next = await action.run(() => post<JobDetail>(`/review/${job.id}/reclassify`, { category: key }));
    if (next) { replaceJob(next); setEdits({}); }
  };
  const makeDraft = async () => {
    const result = await action.run(() => post<Draft>(`/jobs/${job.id}/followup/draft`));
    if (result) { setDraft(result); setSent(false); }
  };
  const sendDraft = async () => {
    if (!draft) return;
    const ok = await action.run(() => post(`/jobs/${job.id}/followup/send`, {
      recipient_email: draft.recipient_email ?? "", subject: draft.subject, body: draft.body,
    }));
    if (ok) setSent(true);
  };

  return (
    <>
      <PageHead
        title={result?.summary || job.subject || `Vorgang #${job.id}`}
        sub={<span className="row"><Link to="/review">← Prüfung</Link><span>Vorgang #{job.id} · {useCase.name}</span></span>}
      >
        <StatusBadge status={job.status} /><PriorityBadge priority={job.priority} />
      </PageHead>
      {!open && <Alert kind="info">Dieser Vorgang ist nicht mehr in der Prüfung. <Link to={`/jobs/${job.id}`}>Zum Vorgang</Link></Alert>}
      <div className="split" style={{ marginTop: open ? 0 : 14 }}>
        <div className="card stack">
          <MailView text={result?.text ?? job.input_text} fields={result?.fields} active={active} onSelect={setActive}
            subject={job.subject} sender={[job.sender_name, job.sender_email && `<${job.sender_email}>`].filter(Boolean).join(" ")} />
          <p className="small faint">Gelb markiert: wo die Angaben in der Mail stehen. Klick auf eine Markierung zeigt das Feld.</p>
        </div>
        <div className="stack">
          <div className="card stack">
            <div className="row between">
              <label className="field" style={{ minWidth: 220 }}>
                Kategorie
                <select value={job.category ?? ""} disabled={!open || action.busy} onChange={(e) => void reclassify(e.target.value)}>
                  {config.categories.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
                </select>
              </label>
              <div className="stack tight" style={{ alignItems: "flex-end" }}>
                <span className="small muted">Sicherheit {formatPercent(job.confidence)}</span>
                <ReasonBadges reasons={job.review_reasons} />
              </div>
            </div>
            {result?.classification_reason && <p className="small muted">Begründung: {result.classification_reason}</p>}
          </div>
          <div className="card">
            <Tabs value={tab} onChange={setTab} items={[{ key: "fields", label: "Felder" }, { key: "payload", label: "Ans Zielsystem" }]} />
            {tab === "fields" && result && (
              <FieldList fields={result.fields} defs={defs} active={active} onSelect={setActive}
                edits={edits} onEdit={open ? (name, value) => setEdits((prev) => ({ ...prev, [name]: value })) : undefined} />
            )}
            {tab === "payload" && (job.payload ? <Json value={job.payload} /> : <p className="muted">Kein Payload (Mapping-Fehler oder noch nicht erzeugt).</p>)}
          </div>
          <Alert>{action.error}</Alert>
          {open && (
            <div className="row between">
              <div className="row">
                <button className="btn ghost" onClick={() => void makeDraft()} disabled={action.busy}>Nachfrage entwerfen</button>
                <button className="btn danger" onClick={() => void reject()} disabled={action.busy}>Ablehnen</button>
              </div>
              <div className="row">
                {dirty && <button className="btn ghost" onClick={() => void save()} disabled={action.busy}>Korrektur übernehmen</button>}
                <button className="btn ok" onClick={() => void approve()} disabled={action.busy}>{dirty ? "Speichern und freigeben" : "Freigeben und zustellen"}</button>
              </div>
            </div>
          )}
        </div>
      </div>
      {draft && (
        <Modal title="Nachfrage an den Absender" onClose={() => setDraft(null)} wide>
          <p className="small muted">Entwurf von {draft.generated_by === "template" ? "der Vorlage" : "dem Sprachmodell"}. Bitte prüfen, die Mail geht erst beim Senden raus.</p>
          <label className="field">An<input value={draft.recipient_email ?? ""} onChange={(e) => setDraft({ ...draft, recipient_email: e.target.value })} /></label>
          <label className="field">Betreff<input value={draft.subject} onChange={(e) => setDraft({ ...draft, subject: e.target.value })} /></label>
          <label className="field">Text<textarea rows={12} value={draft.body} onChange={(e) => setDraft({ ...draft, body: e.target.value })} /></label>
          <Alert>{action.error}</Alert>
          {sent ? <Alert kind="ok">Gesendet.</Alert> : (
            <div className="row end"><button className="btn" onClick={() => void sendDraft()} disabled={action.busy || !draft.recipient_email}>Senden</button></div>
          )}
        </Modal>
      )}
    </>
  );
}
