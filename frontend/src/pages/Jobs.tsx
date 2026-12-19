// Vorgangsliste: Filter, Suche, Nachladen und automatische Aktualisierung.
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { useNavigate } from "react-router-dom";
import { STATUS_LABEL, formatDate, formatPercent, get, type JobPage, type JobSummary, type UseCase } from "../api";
import { Alert, Empty, Loading, PageHead, PriorityBadge, ReasonBadges, StatusBadge, useLoad } from "../components/ui";

const PAGE_SIZE = 50;
const REFRESH_MS = 5000;
const STATUS_OPTIONS = ["queued", "processing", "needs_review", "ready", "delivering", "delivered", "rejected", "failed"];
const IN_FLIGHT = ["queued", "processing", "delivering"];

function errorText(e: unknown): string {
  return e instanceof Error ? e.message : String(e);
}

export default function Jobs() {
  const navigate = useNavigate();
  const useCases = useLoad(() => get<UseCase[]>("/usecases"), []);

  const [status, setStatus] = useState("");
  const [useCaseId, setUseCaseId] = useState("");
  const [search, setSearch] = useState("");
  const [q, setQ] = useState("");

  const [jobs, setJobs] = useState<JobSummary[]>([]);
  const [hasMore, setHasMore] = useState(false);
  const [loading, setLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [error, setError] = useState<string | null>(null);

  // Anzahl geladener Zeilen, damit die Aktualisierung alle bereits geladenen Seiten neu holt.
  const countRef = useRef(0);
  countRef.current = jobs.length;

  const fetchJobs = useCallback(
    (limit: number, offset = 0) =>
      get<JobPage>("/jobs", {
        status: status || undefined,
        use_case_id: useCaseId || undefined,
        q: q || undefined,
        limit,
        offset,
      }),
    [status, useCaseId, q],
  );

  // Neu laden bei Filterwechsel.
  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    setJobs([]);
    fetchJobs(PAGE_SIZE)
      .then((page) => {
        if (cancelled) return;
        setJobs(page.items);
        setHasMore(page.has_more);
        setError(null);
      })
      .catch((e) => { if (!cancelled) setError(errorText(e)); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [fetchJobs]);

  // Aktualisiert die bereits sichtbaren Zeilen (mindestens eine Seite).
  const refresh = useCallback(async () => {
    try {
      const page = await fetchJobs(Math.max(PAGE_SIZE, countRef.current));
      setJobs(page.items);
      setHasMore(page.has_more);
      setError(null);
    } catch (e) {
      setError(errorText(e));
    }
  }, [fetchJobs]);

  // Automatische Aktualisierung, solange Vorgänge in Arbeit sind.
  const inFlight = jobs.some((j) => IN_FLIGHT.includes(j.status));
  useEffect(() => {
    if (!inFlight) return;
    const timer = window.setInterval(() => void refresh(), REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [inFlight, refresh]);

  async function loadMore() {
    setLoadingMore(true);
    try {
      const page = await fetchJobs(PAGE_SIZE, jobs.length);
      setJobs((prev) => [...prev, ...page.items]);
      setHasMore(page.has_more);
    } catch (e) {
      setError(errorText(e));
    } finally {
      setLoadingMore(false);
    }
  }

  function onSearch(e: FormEvent) {
    e.preventDefault();
    setQ(search.trim());
  }

  function openJob(job: JobSummary) {
    navigate(job.status === "needs_review" ? `/review/${job.id}` : `/jobs/${job.id}`);
  }

  const ucName = (id: number) => useCases.data?.find((u) => u.id === id)?.name ?? `#${id}`;

  return (
    <>
      <PageHead title="Vorgänge" sub="Alle eingegangenen Mails und was mit ihnen passiert ist.">
        <button className="btn ghost" onClick={() => void refresh()}>Aktualisieren</button>
      </PageHead>

      <div className="row" style={{ marginBottom: 16, alignItems: "flex-end" }}>
        <label className="field" style={{ minWidth: 180 }}>
          Status
          <select value={status} onChange={(e) => setStatus(e.target.value)}>
            <option value="">Alle Status</option>
            {STATUS_OPTIONS.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
          </select>
        </label>
        <label className="field" style={{ minWidth: 180 }}>
          Use-Case
          <select value={useCaseId} onChange={(e) => setUseCaseId(e.target.value)}>
            <option value="">Alle Use-Cases</option>
            {useCases.data?.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
          </select>
        </label>
        <form className="row grow" onSubmit={onSearch} style={{ minWidth: 260 }}>
          <input
            className="grow"
            placeholder="Betreff, Absender oder Text suchen …"
            value={search}
            onChange={(e) => setSearch(e.target.value)}
            style={{ minWidth: 0 }}
          />
          <button className="btn ghost" type="submit">Suchen</button>
        </form>
      </div>

      <Alert>{error}</Alert>

      <div className="card flat">
        {loading && jobs.length === 0 ? (
          <div style={{ padding: 18 }}><Loading /></div>
        ) : jobs.length === 0 ? (
          <Empty>Keine Vorgänge gefunden.</Empty>
        ) : (
          <>
            <table>
              <thead>
                <tr>
                  <th>#</th>
                  <th>Eingang</th>
                  <th>Betreff</th>
                  <th>Use-Case</th>
                  <th>Kategorie</th>
                  <th>Priorität</th>
                  <th>Sicherheit</th>
                  <th>Status</th>
                </tr>
              </thead>
              <tbody>
                {jobs.map((job) => (
                  <tr key={job.id} className="click" onClick={() => openJob(job)}>
                    <td className="mono">#{job.id}</td>
                    <td>{formatDate(job.created_at)}</td>
                    <td>
                      <div style={{ fontWeight: 600 }}>{job.subject || "(ohne Betreff)"}</div>
                      {(job.sender_name || job.sender_email) && (
                        <div className="small muted">{[job.sender_name, job.sender_email].filter(Boolean).join(" · ")}</div>
                      )}
                      {job.summary && <div className="small muted">{job.summary}</div>}
                    </td>
                    <td>{ucName(job.use_case_id)}</td>
                    <td>{job.category ?? <span className="faint">–</span>}</td>
                    <td><PriorityBadge priority={job.priority} /></td>
                    <td>{formatPercent(job.confidence)}</td>
                    <td>
                      <StatusBadge status={job.status} />
                      {job.status === "needs_review" && (
                        <div style={{ marginTop: 6 }}><ReasonBadges reasons={job.review_reasons} /></div>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
            {hasMore && (
              <div className="row end" style={{ padding: 14 }}>
                <button className="btn ghost small" disabled={loadingMore} onClick={() => void loadMore()}>
                  {loadingMore ? "Lädt …" : "Weitere laden"}
                </button>
              </div>
            )}
          </>
        )}
      </div>
    </>
  );
}
