// Vorgangsdetail: E-Mail mit Belegstellen, Ergebnis, Zustellungen und Payload.
import { useEffect, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  formatDate, formatPercent, get, post,
  type Connector, type Delivery, type FieldDef, type JobDetail as JobDetailData, type UseCase,
} from "../api";
import { FieldList } from "../components/FieldList";
import { MailView } from "../components/MailView";
import { Alert, Json, Loading, PageHead, PriorityBadge, ReasonBadges, StatusBadge, useAction, useLoad } from "../components/ui";

const LIVE_STATUSES = ["queued", "processing", "ready", "delivering"];
const RETRYABLE_STATUSES = ["failed", "rejected"];

export default function JobDetail() {
  const { id = "" } = useParams();
  const job = useLoad(() => get<JobDetailData>(`/jobs/${id}`), [id]);
  const connectors = useLoad(() => get<Connector[]>("/connectors"), []);
  const useCaseId = job.data?.use_case_id;
  const useCase = useLoad(async () => (useCaseId ? get<UseCase>(`/usecases/${useCaseId}`) : null), [useCaseId]);
  const action = useAction();
  const [active, setActive] = useState<string | null>(null);

  const reloadJob = job.reload;
  const status = job.data?.status;
  const live = status !== undefined && LIVE_STATUSES.includes(status);
  useEffect(() => {
    if (!live) return;
    const timer = window.setInterval(() => void reloadJob(), 3000);
    return () => window.clearInterval(timer);
  }, [live, reloadJob]);

  async function retryJob() {
    await action.run(() => post(`/jobs/${id}/retry`));
    await reloadJob();
  }

  async function retryDelivery(delivery: Delivery) {
    await action.run(() => post(`/deliveries/${delivery.id}/retry`));
    await reloadJob();
  }

  const data = job.data;
  if (!data) {
    return (
      <>
        <PageHead title={`Vorgang #${id}`} />
        {job.error ? <Alert>{job.error}</Alert> : <Loading />}
      </>
    );
  }

  const result = data.result;
  const config = useCase.data?.config;
  const categoryFields = config?.categories.find((c) => c.key === result?.category)?.fields ?? [];
  const defs: FieldDef[] = [...(config?.common_fields ?? []), ...categoryFields];
  const sender = data.sender_name || data.sender_email ? `${data.sender_name ?? ""} <${data.sender_email ?? ""}>` : null;
  const connectorName = (connectorId: number) => connectors.data?.find((c) => c.id === connectorId)?.name ?? `Connector #${connectorId}`;

  return (
    <>
      <PageHead title={`Vorgang #${id}`} sub={data.subject ?? undefined}>
        <StatusBadge status={data.status} />
        <PriorityBadge priority={data.priority} />
        {RETRYABLE_STATUSES.includes(data.status) && (
          <button className="btn ghost" disabled={action.busy} onClick={() => void retryJob()}>Neu verarbeiten</button>
        )}
        {data.status === "needs_review" && <Link className="btn" to={`/review/${id}`}>Zur Prüfung</Link>}
      </PageHead>

      {job.error && <Alert>{job.error}</Alert>}
      {action.error && <Alert>{action.error}</Alert>}
      {data.error_message && <Alert>{data.error_message}</Alert>}

      <div className="split">
        <div className="card">
          <div className="card-head"><h2>E-Mail</h2></div>
          <MailView
            text={result?.text ?? data.input_text}
            fields={result?.fields}
            subject={data.subject}
            sender={sender}
            active={active}
            onSelect={setActive}
          />
        </div>

        <div className="stack">
          <div className="card">
            <div className="card-head"><h2>Ergebnis</h2></div>
            {result ? (
              <>
                <dl className="kv">
                  <dt>Kategorie</dt><dd>{result.category_label}</dd>
                  <dt>Zusammenfassung</dt><dd>{result.summary || "–"}</dd>
                  <dt>Sicherheit</dt><dd>{formatPercent(data.confidence)}</dd>
                  <dt>Modell</dt><dd>{data.model_id ?? "–"}</dd>
                  <dt>Use-Case-Version</dt><dd>{data.use_case_version}</dd>
                  <dt>Prüfgründe</dt>
                  <dd>{result.review_reasons.length ? <ReasonBadges reasons={result.review_reasons} /> : "–"}</dd>
                </dl>
                <div className="section-title" style={{ marginTop: 16 }}>Felder</div>
                <FieldList fields={result.fields} defs={defs} active={active} onSelect={setActive} />
              </>
            ) : (
              <p className="muted">Noch kein Ergebnis.</p>
            )}
          </div>

          <div className="card">
            <div className="card-head"><h2>Zustellungen</h2></div>
            {data.deliveries.length === 0 ? (
              <p className="muted">Noch keine Zustellung.</p>
            ) : (
              <div className="stack">
                {data.deliveries.map((d) => (
                  <div key={d.id} className="stack tight" style={{ paddingBottom: 12, borderBottom: "1px solid var(--line)" }}>
                    <div className="row between">
                      <b>{connectorName(d.connector_id)}</b>
                      <StatusBadge status={d.status} />
                    </div>
                    <dl className="kv">
                      <dt>Versuche</dt><dd>{d.attempts}</dd>
                      <dt>HTTP-Status</dt><dd>{d.response_status ?? "–"}</dd>
                      <dt>Referenz</dt><dd>{d.external_reference ?? "–"}</dd>
                      <dt>Zugestellt</dt><dd>{formatDate(d.delivered_at)}</dd>
                      <dt>Nächster Versuch</dt><dd>{formatDate(d.next_attempt_at)}</dd>
                    </dl>
                    {d.last_error && <Alert>{d.last_error}</Alert>}
                    {d.status === "failed" && (
                      <div>
                        <button className="btn small" disabled={action.busy} onClick={() => void retryDelivery(d)}>Erneut zustellen</button>
                      </div>
                    )}
                    <details>
                      <summary className="small muted" style={{ cursor: "pointer" }}>Gesendetes Payload</summary>
                      <div style={{ marginTop: 8 }}><Json value={d.request_payload} /></div>
                    </details>
                  </div>
                ))}
              </div>
            )}
          </div>

          {data.payload && (
            <div className="card">
              <div className="card-head"><h2>Payload</h2></div>
              <Json value={data.payload} />
            </div>
          )}
        </div>
      </div>
    </>
  );
}
