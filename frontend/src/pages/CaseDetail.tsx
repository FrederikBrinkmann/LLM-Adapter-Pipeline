// Ein Vorgang als Durchlauf: in der Prüfung bearbeitbar, sonst mit Zustellverlauf.
import { useEffect, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { BANK_RISKS, SECOND_CHANNEL_HINT, del, formatDate, formatPercent, get, patch, post, type Connector, type Delivery, type JobDetail, type ReplyDraft, type ReplyOptions, type UseCase } from "../api";
import { Flow, fieldDefs } from "../components/Flow";
import ReplyDialog from "../components/ReplyDialog";
import { AiDraftBadge, InjectionWarning, OutgoingError, RiskNotice, SanitizeNote, SpamNotice, TrustBadge, TrustPanel } from "../components/Security";
import { useOptionalAuth } from "../auth";
import { AsyncButton, SkeletonDetail, useDelayedFlag } from "../components/motion";
import { Alert, Json, Loading, Modal, PageHead, StatusBadge, useAction, useConfirm, useLoad } from "../components/ui";

interface Draft { subject: string; body: string; recipient_email: string | null; generated_by: string }
const LIVE = ["queued", "processing", "ready", "delivering"];

export default function CaseDetail() {
  const { id = "" } = useParams();
  const navigate = useNavigate();
  const { data: job, setData: setJob, reload, error } = useLoad(() => get<JobDetail>(`/jobs/${id}`), [id]);
  const { data: useCase } = useLoad(() => (job ? get<UseCase>(`/usecases/${job.use_case_id}`) : Promise.resolve(null)), [job?.use_case_id]);
  const { data: connectors } = useLoad(() => get<Connector[]>("/connectors").catch(() => []), []);
  // Antworten gibt es nur für Vorgänge aus einem Postfach; was erlaubt ist, bestimmt dessen Modus
  const { data: replyOptions } = useLoad(
    () => (job?.source === "mail" ? get<ReplyOptions>(`/jobs/${job.id}/reply`) : Promise.resolve(null)), [job?.id, job?.source]);
  const [reply, setReply] = useState<ReplyDraft | null>(null);
  const [edits, setEdits] = useState<Record<string, unknown>>({});
  const [draft, setDraft] = useState<Draft | null>(null);
  const [sent, setSent] = useState(false);
  const [rejecting, setRejecting] = useState<string | null>(null);
  const action = useAction();
  const confirm = useConfirm();
  const auth = useOptionalAuth();
  const me = auth?.me ?? null;
  const isAdmin = auth?.can("admin") ?? false;
  const [bankVerified, setBankVerified] = useState(false);
  const [verificationNote, setVerificationNote] = useState("");
  const [pending, setPending] = useState<string | null>(null);
  const [draftEdited, setDraftEdited] = useState(false);
  const [reclassifyRunning, setReclassifyRunning] = useState(false);
  const reclassifying = useDelayedFlag(reclassifyRunning, { delay: 0 });

  useEffect(() => {
    setEdits({}); setDraft(null); setReply(null); setRejecting(null);
    setBankVerified(false); setVerificationNote(""); setPending(null);
  }, [id]);
  const live = !!job && LIVE.includes(job.status);
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => void reload(), 2000);
    return () => window.clearInterval(timer);
  }, [live, reload]);

  const crumb = <><Link to="/inbox">Posteingang</Link><span>/</span><span>Vorgang {id}</span></>;
  if (!job) return <><PageHead crumb={crumb} title={`Vorgang ${id}`} />{error ? <Alert>{error}</Alert> : <Loading what="Vorgang" skeleton={<SkeletonDetail />} />}</>;

  const config = useCase?.config;
  const result = job.result;
  const open = job.status === "needs_review";
  const dirty = Object.keys(edits).length > 0;
  const category = config?.categories.find((c) => c.key === job.category);
  const risk = job.security?.policy?.risk ?? [];
  const bank = risk.some((r) => BANK_RISKS.includes(r));
  const approvals = job.security?.approvals ?? [];
  const fourEyes = risk.length > 0 && config?.four_eyes !== false;
  const approvedByMe = approvals.some((a) => a.user_id === me?.user.id);
  const bankReady = !bank || (bankVerified && verificationNote.trim().length >= 5);
  const connectorName = (cid: number) => connectors?.find((c) => c.id === cid)?.name ?? `Zielsystem ${cid}`;
  const target = (job.deliveries.length ? job.deliveries.map((d) => d.connector_id) : category?.connector_ids ?? []).map(connectorName).join(", ");

  const save = async () => {
    const next = await action.run(() => patch<JobDetail>(`/review/${job.id}`, { fields: edits }));
    if (next) { setJob(next); setEdits({}); }
    return next;
  };
  const approve = async () => {
    // Quarantäne: Freigabe nur nach ausdrücklicher Bestätigung (das Backend verlangt confirm_risk)
    if (job.injection_suspected && !(await confirm({
      title: "Trotz Verdacht freigeben?",
      message: "Diese Mail versucht vermutlich, das Sprachmodell zu steuern. Hast du alle Werte mit der Mail verglichen?",
      confirmLabel: "Geprüft, freigeben", danger: true,
    }))) return;
    if (dirty && !(await save())) return;
    const body = {
      ...(job.injection_suspected ? { confirm_risk: true } : {}),
      ...(bank ? { bank_verified: bankVerified, verification_note: verificationNote.trim() } : {}),
    };
    const result = await action.run(() => post<JobDetail & { approval_pending?: string }>(`/review/${job.id}/approve`, body));
    if (result) {
      setPending(result.approval_pending ?? null);
      window.dispatchEvent(new Event("jobs-changed"));
      await reload();
    }
  };
  const releaseSpam = async () => {
    if (await action.run(() => post(`/review/${job.id}/not-spam`))) { window.dispatchEvent(new Event("jobs-changed")); await reload(); }
  };
  const reject = async () => {
    if (await action.run(() => post(`/review/${job.id}/reject`, { reason: rejecting ?? "" }))) navigate("/inbox");
  };
  const reclassify = async (key: string) => {
    if (!key || key === job.category) return;
    if (dirty && !(await confirm({
      title: "Neu einordnen?",
      message: "Mit der neuen Kategorie wird die Mail neu ausgelesen. Deine Korrekturen gehen verloren.",
      confirmLabel: "Neu einordnen",
    }))) return;
    setReclassifyRunning(true);
    const next = await action.run(() => post<JobDetail>(`/review/${job.id}/reclassify`, { category: key }));
    setReclassifyRunning(false);
    if (next) { setJob(next); setEdits({}); }
  };
  const makeDraft = async () => {
    const d = await action.run(() => post<Draft>(`/jobs/${job.id}/followup/draft`));
    if (d) { setDraft(d); setSent(false); setDraftEdited(false); }
  };
  const sendDraft = async () => {
    if (!draft) return;
    if (!(await confirm({
      title: "Nachfrage jetzt senden?",
      message: `Die Mail geht an ${draft.recipient_email}. Das lässt sich nicht rückgängig machen.`,
      confirmLabel: "Jetzt senden",
    }))) return;
    const body = { recipient_email: draft.recipient_email, subject: draft.subject, body: draft.body,
                   generated_by: draft.generated_by, confirm: true };
    if (await action.run(() => post(`/jobs/${job.id}/followup/send`, body))) setSent(true);
  };
  const removeJob = async () => {
    if (!(await confirm({
      title: "Vorgang löschen?",
      message: "Mail-Text, Ergebnis, Prüfungen, Korrekturen und Zustellungen werden sofort gelöscht. Das Protokoll hält nur fest, dass gelöscht wurde.",
      confirmLabel: "Endgültig löschen", danger: true,
    }))) return;
    if (await action.run(() => del(`/jobs/${job.id}`))) {
      window.dispatchEvent(new Event("jobs-changed"));
      navigate("/inbox");
    }
  };
  const makeReply = async () => {
    const d = await action.run(() => post<ReplyDraft>(`/jobs/${job.id}/reply/draft`));
    if (d) setReply(d);
  };
  const retry = async (path: string) => { await action.run(() => post(path)); await reload(); };

  return (
    <>
      <PageHead crumb={crumb} title={job.subject || `Vorgang ${job.id}`} sub={useCase ? `${useCase.name}, eingegangen ${formatDate(job.created_at)}` : undefined}>
        <StatusBadge status={job.status} />
        <TrustBadge trust={job.sender_trust} />
        {["failed", "rejected"].includes(job.status) && <AsyncButton className="btn ghost" action={action} onClick={() => retry(`/jobs/${job.id}/retry`)} pendingLabel="Wird neu verarbeitet …" successLabel="Neu eingereiht">Neu verarbeiten</AsyncButton>}
        {isAdmin && <AsyncButton className="btn ghost danger" action={action} onClick={removeJob} pendingLabel="Wird gelöscht …" successLabel="Gelöscht">Vorgang löschen</AsyncButton>}
      </PageHead>
      <div className="stack">
        <Alert>{action.error}</Alert>
        <Alert>{job.error_message}</Alert>
        <InjectionWarning job={job} />
        <SpamNotice job={job} action={action} onRelease={releaseSpam} />
        <RiskNotice security={job.security} fourEyes={config?.four_eyes !== false} />
        {pending && <Alert kind="info">{pending}</Alert>}
        {result?.trimmed && (result.trimmed.quoted_chars || result.trimmed.signature_chars) ? (
          <p className="small muted">Zitierter Verlauf und lange Signatur wurden vor dem Sprachmodell abgeschnitten; der volle Text steht unter „Technische Angaben“.</p>
        ) : null}
        <SanitizeNote security={job.security} />
        <Flow
          text={result?.text ?? job.input_text}
          subject={job.subject}
          sender={[job.sender_name, job.sender_email && `<${job.sender_email}>`].filter(Boolean).join(" ")}
          result={result}
          defs={fieldDefs(config, job.category)}
          payload={job.payload}
          mappingError={result?.mapping_error}
          target={target || undefined}
          showTarget
          verdict={open ? undefined : job.reviewed_at && job.status !== "rejected" ? "Von einem Menschen geprüft und freigegeben" : job.status === "rejected" ? "Abgelehnt, nicht zugestellt" : job.status === "delivered" ? "Sicher erkannt und ohne Eingriff zugestellt" : undefined}
          edits={open ? edits : undefined}
          onEdit={open ? (name, value) => setEdits((prev) => ({ ...prev, [name]: value })) : undefined}
          placeholder={live ? <Loading label="Wird ausgewertet …" /> : <p className="muted">Für diesen Vorgang gibt es kein Ergebnis.</p>}
          fieldsHead={open && config ? (
            <label className="field" style={{ marginBottom: 10 }}>Kategorie
              <span className="row" style={{ flexWrap: "nowrap" }}>
                <select value={job.category ?? ""} disabled={action.busy} aria-busy={reclassifying || undefined} onChange={(e) => void reclassify(e.target.value)}>
                  {config.categories.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
                </select>
                {reclassifying && <span className="row small muted" style={{ flexWrap: "nowrap" }}><span className="spinner small" aria-hidden="true" />Wird neu eingeordnet …</span>}
              </span>
              <span className="sr-only" role="status">{reclassifying ? "Wird neu eingeordnet" : ""}</span>
            </label>
          ) : undefined}
          mailFoot={(open || replyOptions?.can_draft) && (
            <div className="row">
              {open && <AsyncButton className="btn ghost small" action={action} onClick={makeDraft} pendingLabel="Entwurf wird erzeugt …" successLabel="Entwurf da">Nachfrage an Absender entwerfen</AsyncButton>}
              {replyOptions?.can_draft && <AsyncButton className="btn ghost small" action={action} onClick={makeReply} pendingLabel="Entwurf wird erzeugt …" successLabel="Entwurf da">Antwort entwerfen</AsyncButton>}
            </div>
          )}
          fieldsFoot={open && dirty && <div className="row between"><button className="linkbtn" onClick={() => setEdits({})}>Korrekturen verwerfen</button><AsyncButton className="btn ghost small" action={action} onClick={save} pendingLabel="Wird übernommen …" successLabel="Übernommen">Übernehmen und Datensatz aktualisieren</AsyncButton></div>}
          targetFoot={open && (
            <div className="stack tight">
              {bank && (
                <div className="stack tight section" role="group" aria-label="Bankverbindung bestätigen">
                  <p className="small">{SECOND_CHANNEL_HINT}</p>
                  <label className="check">
                    <input type="checkbox" checked={bankVerified} onChange={(e) => setBankVerified(e.target.checked)} />
                    Über zweiten Kanal verifiziert
                  </label>
                  <label className="field">Wie und mit wem?
                    <input value={verificationNote} maxLength={300} placeholder="z. B. Rückruf bei Frau Kunde unter der Nummer aus den Stammdaten"
                           onChange={(e) => setVerificationNote(e.target.value)} />
                  </label>
                </div>
              )}
              {fourEyes && (
                <p className="small muted">
                  Vier-Augen-Prinzip: {approvals.length === 0 ? "zwei Personen müssen freigeben." : `1 von 2 Freigaben (${formatDate(approvals[0].at)}).`}
                  {approvedByMe && " Du hast schon freigegeben; jetzt ist eine zweite Person dran."}
                </p>
              )}
              <div className="row between">
                <button className="btn danger" onClick={() => setRejecting("")} disabled={action.busy}>Ablehnen</button>
                <AsyncButton className="btn primary" action={action} onClick={approve} disabled={!bankReady || approvedByMe}
                             pendingLabel="Wird freigegeben …" successLabel="Freigegeben">
                  {dirty ? "Speichern und freigeben" : fourEyes && approvals.length === 0 ? "Erste Freigabe" : "Freigeben"}
                </AsyncButton>
              </div>
            </div>
          )}
        />

        <TrustPanel trust={job.security?.sender_trust} />

        {job.deliveries.length > 0 && (
          <div className="card stack">
            <h2>Zustellung</h2>
            {job.deliveries.map((d: Delivery) => (
              <div key={d.id} className="stack tight section">
                <div className="row between">
                  <div className="row"><b>{connectorName(d.connector_id)}</b><StatusBadge status={d.status} /></div>
                  {d.status === "failed" && <AsyncButton className="btn small" action={action} onClick={() => retry(`/deliveries/${d.id}/retry`)} pendingLabel="Wird zugestellt …" successLabel="Neu eingereiht">Erneut zustellen</AsyncButton>}
                </div>
                <p className="small muted">
                  {[
                    d.external_reference && `Nummer im Zielsystem: ${d.external_reference}`,
                    d.delivered_at && `zugestellt ${formatDate(d.delivered_at)}`,
                    `${d.attempts} ${d.attempts === 1 ? "Versuch" : "Versuche"}`,
                    d.status === "pending" && d.next_attempt_at && `nächster Versuch ${formatDate(d.next_attempt_at)}`,
                  ].filter(Boolean).join(", ")}
                </p>
                <Alert>{d.last_error}</Alert>
              </div>
            ))}
          </div>
        )}

        <details className="small muted">
          <summary style={{ cursor: "pointer" }}>Technische Angaben</summary>
          <dl className="kv small" style={{ marginTop: 10 }}>
            <dt>Sicherheit gesamt</dt><dd>{formatPercent(job.confidence)}</dd>
            <dt>Kategorie erkannt mit</dt><dd>{formatPercent(job.classification_confidence)}</dd>
            {result?.classification_reason && <><dt>Begründung</dt><dd>{result.classification_reason}</dd></>}
            <dt>Sprachmodell</dt><dd>{job.model_id ?? "–"}</dd>
            <dt>Anwendungsfall-Version</dt><dd>{job.use_case_version}</dd>
            <dt>Quelle</dt><dd>{job.source}</dd>
          </dl>
          {result?.trimmed?.quoted_chars ? (
            <details style={{ marginTop: 10 }}><summary>Voller Text der Mail (mit Verlauf)</summary><pre className="small" style={{ whiteSpace: "pre-wrap" }}>{job.input_text}</pre></details>
          ) : null}
          {result && <div style={{ marginTop: 10 }}><Json value={result} /></div>}
        </details>
      </div>

      {rejecting !== null && (
        <Modal title="Vorgang ablehnen" onClose={() => setRejecting(null)}>
          <p className="muted">Der Vorgang geht nicht ins Zielsystem. Du kannst ihn später neu verarbeiten.</p>
          <label className="field">Grund (optional)<input autoFocus value={rejecting} onChange={(e) => setRejecting(e.target.value)} /></label>
          <Alert>{action.error}</Alert>
          <div className="row end"><AsyncButton className="btn danger" action={action} onClick={reject} pendingLabel="Wird abgelehnt …" successLabel="Abgelehnt">Ablehnen</AsyncButton></div>
        </Modal>
      )}
      {reply && replyOptions && (
        <ReplyDialog jobId={job.id} options={replyOptions} initial={reply} onClose={() => setReply(null)} />
      )}
      {draft && (
        <Modal title="Nachfrage an den Absender" onClose={() => setDraft(null)} wide>
          <p className="small muted"><AiDraftBadge generatedBy={draft.generated_by} edited={draftEdited} sent={sent} />{" "}Entwurf aus {draft.generated_by === "vorlage" ? "der Vorlage" : "dem Sprachmodell"}. Die Mail geht erst raus, wenn du das Senden bestätigst.</p>
          <label className="field">An (Absender des Vorgangs)<input value={draft.recipient_email ?? "keine Absenderadresse"} readOnly /></label>
          <label className="field">Betreff<input value={draft.subject} maxLength={200} onChange={(e) => { setDraftEdited(true); setDraft({ ...draft, subject: e.target.value }); }} /></label>
          <label className="field">Text<textarea rows={12} value={draft.body} maxLength={20000} onChange={(e) => { setDraftEdited(true); setDraft({ ...draft, body: e.target.value }); }} /></label>
          <OutgoingError failure={action.failure} error={action.error} />
          {sent ? <Alert kind="ok">Gesendet.</Alert> : <div className="row end"><AsyncButton className="btn" action={action} onClick={sendDraft} disabled={!draft.recipient_email} pendingLabel="Wird gesendet …" successLabel="Gesendet">Senden</AsyncButton></div>}
        </Modal>
      )}
    </>
  );
}

