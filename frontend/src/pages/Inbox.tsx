// Posteingang: offene Prüfungen, alle Vorgänge und Fehlgeschlagenes in einer Liste.
import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { REASON_LABEL, STATUS_LABEL, formatDate, formatPercent, get, post, type JobPage, type JobSummary, type UseCase } from "../api";
import { useAuth } from "../auth";
import { AsyncButton, SkeletonTable } from "../components/motion";
import { TrustBadge } from "../components/Security";
import { Alert, Empty, LoadMore, Loading, PageHead, PriorityBadge, StatusBadge, Tabs, useAction, useLoad, useToast } from "../components/ui";

type View = "review" | "all" | "failed" | "spam";
const PAGE_SIZE = 50;
const REFRESH_MS = 5000;
const STATUSES = ["queued", "processing", "needs_review", "ready", "delivering", "delivered", "rejected", "failed"];

export default function Inbox() {
  const { tenant } = useAuth();
  const navigate = useNavigate();
  const [params, setParams] = useSearchParams();
  const raw = params.get("view");
  const view: View = raw === "all" || raw === "failed" || raw === "spam" ? raw : "review";
  const status = view === "failed" || view === "spam" ? view : view === "all" ? params.get("status") ?? "" : "";
  const useCaseId = params.get("usecase") ?? "";
  const q = view === "review" ? "" : params.get("q") ?? "";
  const [search, setSearch] = useState(q);
  useEffect(() => setSearch(q), [q]);

  const { data: useCases } = useLoad(() => get<UseCase[]>("/usecases"), [tenant?.id]);
  const { data: overview, reload: reloadOverview } = useLoad(() => get<{ by_status: Record<string, number> }>("/jobs/overview"), [tenant?.id, view]);
  const [jobs, setJobs] = useState<JobSummary[] | null>(null);
  const [hasMore, setHasMore] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [loadingMore, setLoadingMore] = useState(false);
  const retryAction = useAction();
  const toast = useToast();
  const shown = useRef(0);
  shown.current = jobs?.length ?? 0;
  // Verwirft Antworten, die zu einem früheren Filter gehören
  const generation = useRef(0);

  const fetchPage = useCallback(async (limit: number, offset = 0): Promise<JobPage> => {
    if (view === "review") return { items: await get<JobSummary[]>("/review", { use_case_id: useCaseId }), has_more: false };
    return get<JobPage>("/jobs", { status, use_case_id: useCaseId, q, limit, offset });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [view, status, useCaseId, q, tenant?.id]);

  const load = useCallback(async () => {
    const mine = generation.current;
    try {
      const page = await fetchPage(Math.max(PAGE_SIZE, shown.current));
      if (mine !== generation.current) return;
      setJobs(page.items); setHasMore(page.has_more); setError(null);
    } catch (e) {
      if (mine === generation.current) setError(e instanceof Error ? e.message : String(e));
    }
  }, [fetchPage]);

  useEffect(() => {
    generation.current += 1;
    shown.current = 0;
    setJobs(null);
    void load();
    const timer = window.setInterval(() => { void load(); void reloadOverview(); }, REFRESH_MS);
    return () => window.clearInterval(timer);
  }, [load, reloadOverview]);

  const more = async () => {
    const mine = generation.current;
    setLoadingMore(true);
    try {
      const page = await fetchPage(PAGE_SIZE, jobs?.length ?? 0);
      if (mine === generation.current) { setJobs((prev) => [...(prev ?? []), ...page.items]); setHasMore(page.has_more); }
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoadingMore(false);
    }
  };

  const update = (next: Record<string, string>) => {
    const merged = new URLSearchParams(params);
    for (const [k, v] of Object.entries(next)) v ? merged.set(k, v) : merged.delete(k);
    setParams(merged, { replace: true });
  };
  const onSearch = (e: FormEvent) => { e.preventDefault(); update({ q: search.trim() }); };
  const resetFilters = () => { setSearch(""); setParams({ view }, { replace: true }); };
  const release = async (job: JobSummary) => {
    const done = await retryAction.run(() => post(`/review/${job.id}/not-spam`));
    if (!done) return;
    toast(`Vorgang ${job.id} wird normal verarbeitet.`);
    window.dispatchEvent(new Event("jobs-changed"));
    await load();
    void reloadOverview();
  };
  const retry = async (job: JobSummary) => {
    const done = await retryAction.run(() => post(`/jobs/${job.id}/retry`));
    if (!done) return;
    toast(`Vorgang ${job.id} wird neu verarbeitet.`);
    window.dispatchEvent(new Event("jobs-changed"));
    await load();
    void reloadOverview();
  };
  const by = overview?.by_status ?? {};
  const name = (id: number) => useCases?.find((u) => u.id === id)?.name ?? "";
  const filtered = Boolean(useCaseId || q || (view === "all" && status));

  return (
    <>
      <PageHead title="Posteingang" sub="Was die Pipeline nicht sicher erkannt hat, wartet hier auf dich. Alles andere geht von allein ins Zielsystem." />
      <Tabs<View> label="Ansicht" value={view} onChange={(v) => setParams(useCaseId ? { view: v, usecase: useCaseId } : { view: v })} items={[
        { key: "review", label: <>Zu prüfen <span className={`count ${by.needs_review ? "" : "zero"}`}>{by.needs_review ?? 0}</span></> },
        { key: "all", label: "Alle Vorgänge" },
        { key: "failed", label: <>Fehlgeschlagen {by.failed ? <span className="count">{by.failed}</span> : null}</> },
        { key: "spam", label: <>Spam {by.spam ? <span className="count">{by.spam}</span> : null}</> },
      ]} />
      {view === "spam" && <p className="small muted">Vor dem Sprachmodell aussortiert: nicht zugestellt, nicht beantwortet, im Postfach unverändert. Mit „Kein Spam“ geht ein Vorgang in die normale Verarbeitung.</p>}
      <div className="row" style={{ marginBottom: 14 }}>
        <select aria-label="Anwendungsfall" style={{ width: "auto", maxWidth: "100%" }} value={useCaseId} onChange={(e) => update({ usecase: e.target.value })}>
          <option value="">Alle Anwendungsfälle</option>
          {useCases?.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
        {view === "all" && (
          <select aria-label="Status" style={{ width: "auto" }} value={status} onChange={(e) => update({ status: e.target.value })}>
            <option value="">Jeder Status</option>
            {STATUSES.map((s) => <option key={s} value={s}>{STATUS_LABEL[s]}</option>)}
          </select>
        )}
        {view !== "review" && (
          <form role="search" className="row grow" style={{ flexWrap: "nowrap", minWidth: 220 }} onSubmit={onSearch}>
            <input type="search" aria-label="Vorgänge durchsuchen" placeholder="Betreff, Absender oder Text" value={search} onChange={(e) => setSearch(e.target.value)} />
            <button className="btn ghost" type="submit">Suchen</button>
          </form>
        )}
        {filtered && <button type="button" className="linkbtn small" onClick={resetFilters}>Filter zurücksetzen</button>}
      </div>
      <Alert>{error}</Alert>
      <Alert>{retryAction.error}</Alert>
      <div className="card flat overflow">
        {!jobs ? !error && <Loading what="Vorgänge" skeleton={<SkeletonTable rows={6} cols={6} />} /> : jobs.length === 0 ? (
          filtered ? <Empty title="Keine Treffer">Ändere den Filter oder die Suche.</Empty>
            : view === "review" ? <Empty title="Nichts zu prüfen" action={<Link className="btn ghost" to="/demo">Beispielmail einliefern</Link>}>Alles, was sicher erkannt wurde, ist schon im Zielsystem.</Empty>
            : view === "failed" ? <Empty title="Keine Fehler">Alle Vorgänge wurden verarbeitet.</Empty>
            : view === "spam" ? <Empty title="Kein Spam">Der Filter hat nichts aussortiert.</Empty>
            : <Empty title="Noch keine Vorgänge" action={<Link className="btn ghost" to="/demo">Beispielmail einliefern</Link>}>Sobald Mails eingehen, stehen sie hier.</Empty>
        ) : (
          <table>
            <caption className="sr-only">{view === "review" ? "Vorgänge zur Prüfung, dringende zuerst" : view === "failed" ? "Fehlgeschlagene Vorgänge" : view === "spam" ? "Als Spam aussortierte Vorgänge" : "Alle Vorgänge, neueste zuerst"}</caption>
            <thead><tr><th>Vorgang</th><th>Anwendungsfall</th><th>{view === "review" ? "Warum prüfen?" : view === "spam" ? "Gründe" : "Status"}</th><th>Priorität</th><th>Sicherheit</th><th>Eingang</th>{(view === "failed" || view === "spam") && <th><span className="sr-only">Aktionen</span></th>}</tr></thead>
            <tbody>
              {jobs.map((job) => (
                <tr key={job.id} className={`click inbox-row ${job.priority ?? ""}`} onClick={() => navigate(`/inbox/${job.id}`)}>
                  <td style={{ minWidth: 240 }}>
                    <Link className="title" style={{ color: "inherit", textDecoration: "none" }} to={`/inbox/${job.id}`} onClick={(e) => e.stopPropagation()}>
                      {job.summary || job.subject || `Vorgang ${job.id}`}
                    </Link>
                    <div className="small muted">{job.sender_name || job.sender_email || "Unbekannter Absender"}</div>
                    {(job.injection_suspected || (job.sender_trust && job.sender_trust.level !== "normal")) && (
                      <div className="row" style={{ gap: 4, marginTop: 2 }}>
                        {job.injection_suspected && <span className="badge err">Quarantäne</span>}
                        {job.sender_trust && job.sender_trust.level !== "normal" && <TrustBadge trust={job.sender_trust} />}
                      </div>
                    )}
                  </td>
                  <td className="small">{name(job.use_case_id)}</td>
                  <td>
                    {view === "review"
                      ? <span className="small">{job.review_reasons.map((r) => REASON_LABEL[r] ?? r).join(", ") || "Freigabe nötig"}</span>
                      : view === "spam"
                        ? <span className="small">{job.spam?.reasons.join(", ") || "Spam"}</span>
                        : <StatusBadge status={job.status} />}
                  </td>
                  <td><PriorityBadge priority={job.priority} /></td>
                  <td className="num">{formatPercent(job.confidence)}</td>
                  <td className="small num" style={{ whiteSpace: "nowrap" }}>{formatDate(job.created_at)}</td>
                  {view === "failed" && (
                    <td style={{ textAlign: "right" }} onClick={(e) => e.stopPropagation()}>
                      <AsyncButton className="btn ghost small" action={retryAction} aria-label={`Vorgang ${job.id} neu verarbeiten`} onClick={() => retry(job)} pendingLabel="Wird eingereiht …" successLabel="Eingereiht">Neu verarbeiten</AsyncButton>
                    </td>
                  )}
                  {view === "spam" && (
                    <td style={{ textAlign: "right" }} onClick={(e) => e.stopPropagation()}>
                      <AsyncButton className="btn ghost small" action={retryAction} aria-label={`Vorgang ${job.id} ist kein Spam`} onClick={() => release(job)} pendingLabel="Wird freigegeben …" successLabel="Freigegeben">Kein Spam</AsyncButton>
                    </td>
                  )}
                </tr>
              ))}
            </tbody>
          </table>
        )}
        {jobs && view !== "review" && <LoadMore shown={jobs.length} hasMore={hasMore} busy={loadingMore} onMore={() => void more()} />}
      </div>
    </>
  );
}
