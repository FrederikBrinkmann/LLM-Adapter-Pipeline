// Auswertung eines Anwendungsfalls: Status, Automatisierung und wie oft Felder korrigiert wurden.
import { Link } from "react-router-dom";
import { STATUS_LABEL, formatPercent, get, type UseCaseConfig, type UseCaseStats } from "../api";
import { SkeletonCards } from "./motion";
import { Alert, Empty, Loading, useLoad } from "./ui";

export function UseCaseStatsPanel({ useCaseId, config }: { useCaseId: number; config: UseCaseConfig }) {
  const { data: stats, error } = useLoad(() => get<UseCaseStats>(`/usecases/${useCaseId}/stats`), [useCaseId]);
  if (error) return <Alert>{error}</Alert>;
  if (!stats) return <Loading what="Kennzahlen" skeleton={<SkeletonCards count={4} />} />;
  if (stats.total === 0) {
    return (
      <div className="card">
        <Empty title="Noch keine Vorgänge" action={<Link className="btn ghost" to={`/demo?usecase=${useCaseId}`}>Beispielmail vorführen</Link>}>
          Sobald Mails für diesen Anwendungsfall eingehen, siehst du hier, wie viel ohne Eingriff durchläuft und welche Felder oft korrigiert werden.
        </Empty>
      </div>
    );
  }
  const categoryLabel = (key: string) => config.categories.find((c) => c.key === key)?.label ?? key;
  const fieldLabel = (category: string, name: string) => {
    const cat = config.categories.find((c) => c.key === category);
    const def = [...(config.common_fields ?? []), ...(cat?.fields ?? [])].find((f) => f.name === name);
    return name === "category" ? "Kategorie" : def?.label || name;
  };

  return (
    <div className="stack">
      <div className="card stat-row">
        <div className="stat"><b>{stats.total}</b><span>Vorgänge</span></div>
        <div className="stat"><b>{formatPercent(stats.automation_rate)}</b><span>ohne Eingriff zugestellt</span></div>
        <div className="stat"><b>{formatPercent(stats.avg_confidence)}</b><span>mittlere Sicherheit</span></div>
        <div className="stat"><b>{stats.reviewed}</b><span>von Menschen geprüft</span></div>
      </div>
      <div className="uc-grid">
        <div className="card stack">
          <h3>Nach Status</h3>
          <dl className="kv">
            {Object.entries(stats.by_status).map(([status, count]) => <Row key={status} label={STATUS_LABEL[status] ?? status} value={count} />)}
          </dl>
        </div>
        <div className="card stack">
          <h3>Nach Kategorie</h3>
          <dl className="kv">
            {Object.entries(stats.by_category).map(([key, count]) => <Row key={key} label={categoryLabel(key)} value={count} />)}
          </dl>
        </div>
      </div>
      <div className="card flat">
        <div className="card-head"><h3>Korrekturen in der Prüfung</h3></div>
        {stats.corrections.length === 0 ? <Empty>Bisher wurde kein Feld korrigiert.</Empty> : (
          <table>
            <caption className="sr-only">Korrekturen je Feld</caption>
            <thead><tr><th>Feld</th><th>Kategorie</th><th>Korrigiert</th><th>Anteil der Prüfungen</th></tr></thead>
            <tbody>
              {stats.corrections.map((c) => (
                <tr key={`${c.category}-${c.field}`}>
                  <td>{fieldLabel(c.category, c.field)}</td>
                  <td>{categoryLabel(c.category)}</td>
                  <td className="num">{c.count}×</td>
                  <td className="num">{formatPercent(c.rate)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
        <p className="small muted" style={{ padding: "0 18px 14px" }}>Oft korrigierte Felder brauchen meist eine genauere Beschreibung oder ein Beispiel.</p>
      </div>
    </div>
  );
}

function Row({ label, value }: { label: string; value: number }) {
  return <><dt>{label}</dt><dd className="num">{value}</dd></>;
}
