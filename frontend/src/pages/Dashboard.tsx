import { Link } from "react-router-dom";
import { get, formatPercent, type UseCase } from "../api";
import { useAuth } from "../auth";
import { Empty, Loading, PageHead, useLoad } from "../components/ui";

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

  const review = by.needs_review ?? 0;
  const failed = by.failed ?? 0;

  return (
    <>
      <PageHead title={tenant?.name ?? "Übersicht"} />
      <div className="today">
        <Link to="/inbox" className={`today-main ${review ? "todo" : ""}`}>
          <b className="num">{review}</b>
          <span>{review === 1 ? "Vorgang wartet auf deine Prüfung" : review ? "Vorgänge warten auf deine Prüfung" : "Nichts zu prüfen"}</span>
        </Link>
        <dl className="today-side">
          <div><dt>In Arbeit</dt><dd className="num">{open}</dd></div>
          <div><dt>Zugestellt</dt><dd className="num"><Link to="/inbox?view=all&status=delivered">{by.delivered ?? 0}</Link></dd></div>
          <div><dt>Fehlgeschlagen</dt><dd className="num" style={{ color: failed ? "var(--err)" : undefined }}><Link to="/inbox?view=failed" style={{ color: "inherit" }}>{failed}</Link></dd></div>
        </dl>
      </div>
      <div className="row between" style={{ margin: "28px 0 12px" }}>
        <h2>So laufen die Use-Cases</h2>
        {can("admin") && <Link className="btn ghost small" to="/usecases">Use-Cases bearbeiten</Link>}
      </div>
      <div className="card flat overflow">
        {!useCases ? <div style={{ padding: 18 }}><Loading /></div> : useCases.length === 0 ? (
          <Empty title="Noch kein Use-Case" action={can("admin") && <Link className="btn" to="/usecases">Use-Case anlegen</Link>}>Lege fest, welche Mails eingehen und was daraus ausgelesen wird.</Empty>
        ) : (
          <table>
            <thead><tr><th>Use-Case</th><th>Vorgänge</th><th style={{ width: "30%" }}>Ohne Eingriff zugestellt</th><th>Mittlere Sicherheit</th><th /></tr></thead>
            <tbody>
              {useCases.map((u) => (
                <tr key={u.id}>
                  <td><Link className="title" style={{ fontWeight: 650 }} to={`/inbox?view=all&usecase=${u.id}`}>{u.name}</Link><div className="small muted">{u.description}</div></td>
                  <td className="num">{u.stats?.total ?? 0}</td>
                  <td>
                    {u.stats?.automation_rate == null ? <span className="faint">noch keine Vorgänge</span> : (
                      <span className="rate"><span className="num">{formatPercent(u.stats.automation_rate)}</span><i><b style={{ width: formatPercent(u.stats.automation_rate).replace(" ", "") }} /></i></span>
                    )}
                  </td>
                  <td className="num">{formatPercent(u.stats?.avg_confidence)}</td>
                  <td style={{ textAlign: "right" }}><Link className="btn ghost small" to={`/demo?usecase=${u.id}`}>Vorführen</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
