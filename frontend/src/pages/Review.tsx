import { useNavigate } from "react-router-dom";
import { formatDate, formatPercent, get, type JobSummary, type UseCase } from "../api";
import { useAuth } from "../auth";
import { Empty, Loading, PageHead, PriorityBadge, ReasonBadges, useLoad } from "../components/ui";

export default function Review() {
  const { tenant } = useAuth();
  const navigate = useNavigate();
  const { data, reload, loading } = useLoad(async () => {
    const [jobs, useCases] = await Promise.all([get<JobSummary[]>("/review"), get<UseCase[]>("/usecases")]);
    return { jobs, names: new Map(useCases.map((u) => [u.id, u.name])) };
  }, [tenant?.id]);

  return (
    <>
      <PageHead title="Prüfung" sub="Vorgänge, bei denen die Pipeline unsicher war oder eine Freigabe verlangt ist. Dringende stehen oben.">
        <button className="btn ghost" onClick={() => void reload()} disabled={loading}>Aktualisieren</button>
      </PageHead>
      <div className="card flat">
        {!data ? <div style={{ padding: 16 }}><Loading /></div> : data.jobs.length === 0 ? (
          <Empty>Nichts zu prüfen. Alles, was sicher erkannt wurde, ist schon im Zielsystem.</Empty>
        ) : (
          <table>
            <thead><tr><th>Priorität</th><th>Vorgang</th><th>Use-Case</th><th>Warum prüfen?</th><th>Sicherheit</th><th>Eingang</th></tr></thead>
            <tbody>
              {data.jobs.map((job) => (
                <tr key={job.id} className="click" onClick={() => navigate(`/review/${job.id}`)}>
                  <td><PriorityBadge priority={job.priority} /></td>
                  <td>
                    <b>{job.summary || job.subject || `Vorgang #${job.id}`}</b>
                    <div className="small muted">{job.sender_name || job.sender_email || "–"}{job.subject && job.summary ? ` · ${job.subject}` : ""}</div>
                  </td>
                  <td>{data.names.get(job.use_case_id) ?? "–"}<div className="small faint">{job.category}</div></td>
                  <td><ReasonBadges reasons={job.review_reasons} />{job.missing_fields.length > 0 && <div className="small muted" style={{ marginTop: 4 }}>fehlt: {job.missing_fields.join(", ")}</div>}</td>
                  <td>{formatPercent(job.confidence)}</td>
                  <td className="small">{formatDate(job.created_at)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
