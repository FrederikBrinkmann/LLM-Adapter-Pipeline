import { useCallback, useEffect, useState, type FormEvent } from "react";
import { formatDate, get, type AuditEntry } from "../api";
import { Alert, Empty, Loading, PageHead, useAction } from "../components/ui";

const PAGE_SIZE = 100;
const DETAILS_MAX = 120;

function compactDetails(details: Record<string, unknown> | null | undefined): string {
  if (!details || Object.keys(details).length === 0) return "–";
  const text = JSON.stringify(details);
  return text.length > DETAILS_MAX ? `${text.slice(0, DETAILS_MAX)}…` : text;
}

export default function Audit() {
  const [input, setInput] = useState("");
  const [filter, setFilter] = useState("");
  const [rows, setRows] = useState<AuditEntry[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const { busy, error, run } = useAction();

  const fetchPage = useCallback(
    async (offset: number) => {
      const data = await run(() => get<AuditEntry[]>("/audit", { action: filter, limit: PAGE_SIZE, offset }));
      if (!data) return;
      setRows((prev) => (offset === 0 ? data : [...prev, ...data]));
      setHasMore(data.length === PAGE_SIZE);
    },
    [filter, run],
  );

  useEffect(() => {
    void fetchPage(0);
  }, [fetchPage]);

  const apply = (e: FormEvent) => {
    e.preventDefault();
    setFilter(input.trim());
  };

  const reset = () => {
    setInput("");
    setFilter("");
  };

  return (
    <>
      <PageHead title="Protokoll">
        <form className="row" onSubmit={apply}>
          <input
            className="inline"
            style={{ width: 260 }}
            placeholder="Aktion beginnt mit …"
            value={input}
            onChange={(e) => setInput(e.target.value)}
          />
          {filter && (
            <button type="button" className="btn ghost small" onClick={reset}>Filter zurücksetzen</button>
          )}
        </form>
      </PageHead>

      <Alert>{error}</Alert>

      {busy && rows.length === 0 && <Loading />}
      {!busy && rows.length === 0 && !error && <Empty>Keine Einträge.</Empty>}

      {rows.length > 0 && (
        <div className="card flat">
          <table className="compact">
            <thead>
              <tr>
                <th>Zeit</th>
                <th>Wer</th>
                <th>Aktion</th>
                <th>Ziel</th>
                <th>Details</th>
              </tr>
            </thead>
            <tbody>
              {rows.map((r) => (
                <tr key={r.id}>
                  <td style={{ whiteSpace: "nowrap" }}>{formatDate(r.created_at)}</td>
                  <td>{r.actor || "–"}</td>
                  <td><span className="mono">{r.action}</span></td>
                  <td>
                    {r.target_type
                      ? (r.target_id !== null ? `${r.target_type} #${r.target_id}` : r.target_type)
                      : "–"}
                  </td>
                  <td>
                    <span className="mono" title={JSON.stringify(r.details ?? {}, null, 2)}>
                      {compactDetails(r.details)}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {busy && rows.length > 0 && <div style={{ marginTop: 12 }}><Loading /></div>}
      {hasMore && !busy && (
        <div className="row end" style={{ marginTop: 12 }}>
          <button className="btn ghost" onClick={() => void fetchPage(rows.length)}>Weitere laden</button>
        </div>
      )}
    </>
  );
}
