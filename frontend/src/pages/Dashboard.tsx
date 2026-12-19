import { Link } from "react-router-dom";
import { get, formatPercent, STATUS_LABEL, type UseCase } from "../api";
import { useAuth } from "../auth";
import { Loading, PageHead, useLoad } from "../components/ui";

interface Stats {
  total: number; by_status: Record<string, number>; reviewed: number;
  automation_rate: number | null; avg_confidence: number | null;
}

export default function Dashboard() {
  const { tenant, can } = useAuth();
  const { data: overview } = useLoad(() => get<{ by_status: Record<string, number>; total: number }>("/jobs/overview"), [tenant?.id]);
  const { data: useCases } = useLoad(async () => {
    const list = await get<UseCase[]>("/usecases");
    const stats = await Promise.all(list.map((u) => get<Stats>(`/usecases/${u.id}/stats`).catch(() => null)));
    return list.map((u, i) => ({ ...u, stats: stats[i] }));
  }, [tenant?.id]);

  const by = overview?.by_status ?? {};
  const open = (by.queued ?? 0) + (by.processing ?? 0) + (by.ready ?? 0) + (by.delivering ?? 0);

  return (
    <>
      <PageHead title={tenant?.name ?? "Übersicht"} sub="Was gerade ansteht und wie gut die Use-Cases laufen.">
        <Link className="btn ghost" to="/playground">Playground öffnen</Link>
      </PageHead>
      <div className="grid3" style={{ gridTemplateColumns: "repeat(4, 1fr)", marginBottom: 18 }}>
        <Link to="/review" className="card stat" style={{ textDecoration: "none", color: "inherit" }}>
          <b style={{ color: (by.needs_review ?? 0) > 0 ? "var(--co)" : undefined }}>{by.needs_review ?? 0}</b><span>{STATUS_LABEL.needs_review}</span>
        </Link>
        <div className="card stat"><b>{open}</b><span>In Bearbeitung</span></div>
        <div className="card stat"><b>{by.delivered ?? 0}</b><span>{STATUS_LABEL.delivered}</span></div>
        <Link to="/jobs?status=failed" className="card stat" style={{ textDecoration: "none", color: "inherit" }}>
          <b style={{ color: (by.failed ?? 0) > 0 ? "var(--err)" : undefined }}>{by.failed ?? 0}</b><span>{STATUS_LABEL.failed}</span>
        </Link>
      </div>
      <div className="card flat">
        <div className="card-head" style={{ padding: "14px 16px 0" }}><h2>Use-Cases</h2>{can("admin") && <Link className="btn ghost small" to="/usecases">Verwalten</Link>}</div>
        {!useCases ? <div style={{ padding: 16 }}><Loading /></div> : (
          <table>
            <thead><tr><th>Use-Case</th><th>Vorgänge</th><th>Ohne Eingriff zugestellt</th><th>Geprüft</th><th>Ø Sicherheit</th><th /></tr></thead>
            <tbody>
              {useCases.map((u) => (
                <tr key={u.id}>
                  <td><b>{u.name}</b><div className="small muted">{u.description}</div></td>
                  <td>{u.stats?.total ?? 0}</td>
                  <td>{formatPercent(u.stats?.automation_rate)}</td>
                  <td>{u.stats?.reviewed ?? 0}</td>
                  <td>{formatPercent(u.stats?.avg_confidence)}</td>
                  <td style={{ textAlign: "right" }}><Link className="btn ghost small" to={`/playground?usecase=${u.id}`}>Testen</Link></td>
                </tr>
              ))}
              {useCases.length === 0 && <tr><td colSpan={6} className="muted">Noch keine Use-Cases.</td></tr>}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
