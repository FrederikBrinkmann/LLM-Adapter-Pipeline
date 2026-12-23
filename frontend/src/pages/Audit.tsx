import { useCallback, useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { formatDate, get, type AuditEntry } from "../api";
import { useAuth } from "../auth";
import { SkeletonTable } from "../components/motion";
import { Alert, Empty, LoadMore, Loading, PageHead, useAction } from "../components/ui";

const PAGE_SIZE = 100;

/** Bereiche zum Filtern; das Backend filtert nach dem Anfang der Aktion. */
const AREAS: { prefix: string; label: string }[] = [
  { prefix: "review.", label: "Prüfung" },
  { prefix: "job.", label: "Verarbeitung" },
  { prefix: "delivery.", label: "Zustellung" },
  { prefix: "followup.", label: "Nachfragen" },
  { prefix: "use_case.", label: "Anwendungsfälle" },
  { prefix: "mailbox.", label: "Postfächer" },
  { prefix: "connector.", label: "Zielsysteme" },
  { prefix: "member.", label: "Mitglieder" },
  { prefix: "invite.", label: "Einladungen" },
  { prefix: "api_key.", label: "API-Keys" },
  { prefix: "tenant.", label: "Mandant" },
  { prefix: "demo_target.", label: "Demo-Zielsystem" },
];

export const ACTION_LABEL: Record<string, string> = {
  "review.corrected": "Felder korrigiert",
  "review.reclassified": "Kategorie geändert",
  "review.approved": "Freigegeben",
  "review.rejected": "Abgelehnt",
  "job.requeued": "Neu verarbeitet",
  "job.failed": "Verarbeitung fehlgeschlagen",
  "delivery.delivered": "Zugestellt",
  "delivery.failed": "Zustellung fehlgeschlagen",
  "delivery.retried": "Zustellung wiederholt",
  "followup.sent": "Nachfrage gesendet",
  "use_case.created": "Anwendungsfall angelegt",
  "use_case.updated": "Anwendungsfall geändert",
  "use_case.config_saved": "Neue Version gespeichert",
  "mailbox.created": "Postfach angelegt",
  "mailbox.updated": "Postfach geändert",
  "connector.created": "Zielsystem angelegt",
  "connector.updated": "Zielsystem geändert",
  "connector.tested": "Zielsystem getestet",
  "connector.checked": "Verbindung zum Zielsystem getestet",
  "member.role_changed": "Rolle geändert",
  "member.removed": "Mitglied entfernt",
  "invite.created": "Einladung erstellt",
  "invite.revoked": "Einladung zurückgezogen",
  "invite.accepted": "Einladung angenommen",
  "api_key.created": "API-Key erzeugt",
  "api_key.revoked": "API-Key widerrufen",
  "tenant.created": "Mandant angelegt",
  "tenant.updated": "Mandant geändert",
  "tenant.deleted": "Mandant gelöscht",
  "tenant.settings_updated": "Einstellungen geändert",
  "demo_target.cleared": "Demo-Zielsystem geleert",
  "user.created": "Benutzer angelegt",
  "auth.login": "Angemeldet",
  "auth.login_failed": "Anmeldung fehlgeschlagen",
  "auth.terms_accepted": "Nutzungsbedingungen akzeptiert",
  "account.deleted": "Konto gelöscht",
};

const DETAIL_LABEL: Record<string, string> = {
  name: "Name", prefix: "Beginnt mit", role: "Rolle", reason: "Grund", note: "Notiz", version: "Version",
  fields: "Felder", from: "von", to: "nach", reference: "Nummer", job_id: "Vorgang", slug: "Kürzel", type: "Typ",
  ok: "Erfolgreich", status_code: "HTTP-Status", keys: "Felder", active: "Aktiv", secrets_changed: "Geheimnisse geändert",
};

function formatDetail(value: unknown): string {
  if (Array.isArray(value)) return value.join(", ");
  if (typeof value === "boolean") return value ? "ja" : "nein";
  if (value && typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function Details({ details }: { details: Record<string, unknown> | null | undefined }) {
  const entries = Object.entries(details ?? {}).filter(([, v]) => v !== null && v !== "" && !(Array.isArray(v) && !v.length));
  if (!entries.length) return <span className="faint">–</span>;
  return (
    <span className="small">
      {entries.map(([k, v], i) => (
        <span key={k}>{i > 0 && " · "}<span className="muted">{DETAIL_LABEL[k] ?? k}:</span> {formatDetail(v)}</span>
      ))}
    </span>
  );
}

function Target({ entry }: { entry: AuditEntry }) {
  const { target_type: type, target_id: id } = entry;
  const jobId = type === "job" ? id : type === "delivery" ? (entry.details?.job_id as number | undefined) : undefined;
  if (jobId !== undefined && jobId !== null) return <Link to={`/inbox/${jobId}`}>Vorgang {jobId}</Link>;
  if (type === "use_case" && id) return <Link to={`/usecases/${id}`}>Anwendungsfall {id}</Link>;
  if (!type) return <span className="faint">–</span>;
  return <span className="muted">{id ? `${type} ${id}` : type}</span>;
}

export default function Audit() {
  const { tenant } = useAuth();
  const [area, setArea] = useState("");
  const [rows, setRows] = useState<AuditEntry[] | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const { busy, error, run } = useAction();

  const fetchPage = useCallback(
    async (offset: number) => {
      const data = await run(() => get<AuditEntry[]>("/audit", { action: area, limit: PAGE_SIZE, offset }));
      if (!data) return;
      setRows((prev) => (offset === 0 ? data : [...(prev ?? []), ...data]));
      setHasMore(data.length === PAGE_SIZE);
    },
    [area, run],
  );

  useEffect(() => {
    setRows(null);
    void fetchPage(0);
  }, [fetchPage, tenant?.id]);

  return (
    <>
      <PageHead title="Protokoll" sub="Wer wann was in diesem Mandanten getan hat, neueste Einträge zuerst.">
        <label className="field">
          Bereich
          <select value={area} onChange={(e) => setArea(e.target.value)}>
            <option value="">Alle Bereiche</option>
            {AREAS.map((a) => <option key={a.prefix} value={a.prefix}>{a.label}</option>)}
          </select>
        </label>
      </PageHead>

      <Alert>{error}</Alert>
      {!rows && busy && <Loading what="Protokoll" skeleton={<SkeletonTable rows={8} cols={5} />} />}
      {rows && rows.length === 0 && (
        <div className="card">
          <Empty title={area ? "Keine Einträge in diesem Bereich" : "Noch keine Einträge"}>
            {area ? "Wähle einen anderen Bereich." : "Sobald jemand etwas einrichtet oder prüft, steht es hier."}
          </Empty>
        </div>
      )}

      {rows && rows.length > 0 && (
        <div className="card flat">
          <table className="compact">
            <caption className="sr-only">Protokolleinträge, neueste zuerst</caption>
            <thead>
              <tr><th>Zeit</th><th>Wer</th><th>Was</th><th>Betrifft</th><th>Einzelheiten</th></tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td className="num" style={{ whiteSpace: "nowrap" }}>{formatDate(r.created_at)}</td>
                  <td>{r.actor || "–"}</td>
                  <td>
                    {ACTION_LABEL[r.action] ?? r.action}
                    {ACTION_LABEL[r.action] && <div className="mono faint">{r.action}</div>}
                  </td>
                  <td><Target entry={r} /></td>
                  <td><Details details={r.details} /></td>
                </tr>
              ))}
            </tbody>
          </table>
          <LoadMore shown={rows.length} hasMore={hasMore} busy={busy} onMore={() => void fetchPage(rows.length)} />
        </div>
      )}
    </>
  );
}
