import { useState } from "react";
import { Link } from "react-router-dom";
import { get, formatPercent, session, type ApiKey, type Mailbox, type UseCase, type UseCaseStats as Stats } from "../api";
import { useAuth } from "../auth";
import { Bone, LoadRegion, SkeletonTable } from "../components/motion";
import { Alert, Empty, Loading, PageHead, useLoad } from "../components/ui";

interface Step { title: string; text: string; done: boolean; to: string; action: string; alt?: { to: string; label: string } }

/** Erste Schritte für Admins, bis alles eingerichtet ist (oder ausgeblendet wurde). */
function Onboarding({ tenantId, useCases, total }: { tenantId: number; useCases: UseCase[]; total: number }) {
  const [hidden, setHidden] = useState(() => session.onboardingHidden(tenantId));
  const { data: inbound } = useLoad(async () => {
    const [mailboxes, keys] = await Promise.all([
      get<Mailbox[]>("/mailboxes").catch(() => [] as Mailbox[]),
      get<ApiKey[]>("/api-keys").catch(() => [] as ApiKey[]),
    ]);
    return { mailboxes: mailboxes.length, keys: keys.filter((k) => !k.revoked_at).length };
  }, [tenantId]);
  if (hidden || !inbound) return null;

  const steps: Step[] = [
    {
      title: "Anwendungsfall wählen",
      text: "Lege fest, welche Mails erkannt und welche Angaben ausgelesen werden. Die Vorlagen kannst du übernehmen oder anpassen.",
      done: useCases.some((u) => u.active), to: "/usecases", action: "Anwendungsfälle ansehen",
      alt: { to: "/playground", label: "Erst ausprobieren" },
    },
    {
      title: "Postfach verbinden",
      text: "Neue Mails kommen aus einem Postfach oder über die Schnittstelle mit einem API-Key.",
      done: inbound.mailboxes > 0 || inbound.keys > 0, to: "/mailboxes", action: "Postfach verbinden",
      alt: { to: "/api-keys", label: "API-Key anlegen" },
    },
    {
      title: "Ergebnisse prüfen",
      text: "Was sicher erkannt wurde, geht von allein ins Zielsystem. Den Rest prüfst du im Posteingang.",
      done: total > 0, to: "/inbox", action: "Zum Posteingang",
      alt: { to: "/demo", label: "Beispielmail vorführen" },
    },
  ];
  const doneCount = steps.filter((s) => s.done).length;
  if (doneCount === steps.length) return null;
  const hide = () => { session.hideOnboarding(tenantId); setHidden(true); };

  return (
    <section className="card onboarding" aria-labelledby="onboarding-title">
      <div className="row between">
        <div>
          <h2 id="onboarding-title">Erste Schritte</h2>
          <p className="small muted">{doneCount} von {steps.length} erledigt</p>
        </div>
        <button type="button" className="linkbtn small" onClick={hide}>Ausblenden</button>
      </div>
      <ol className="steps">
        {steps.map((step, i) => (
          <li key={step.title} className={step.done ? "done" : ""}>
            <span className="step-num" aria-hidden="true">{step.done ? "✓" : i + 1}</span>
            <div className="stack tight">
              <div className="row" style={{ gap: 8 }}><h3>{step.title}</h3>{step.done && <span className="badge ok">Erledigt</span>}</div>
              <p className="small muted">{step.text}</p>
              {!step.done && (
                <div className="row">
                  <Link className="btn small" to={step.to}>{step.action}</Link>
                  {step.alt && <Link className="btn ghost small" to={step.alt.to}>{step.alt.label}</Link>}
                </div>
              )}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}

export default function Dashboard() {
  const { tenant, can } = useAuth();
  const { data: overview, error: overviewError } = useLoad(() => get<{ by_status: Record<string, number>; total: number }>("/jobs/overview"), [tenant?.id]);
  const { data: useCases, error: useCasesError } = useLoad(async () => {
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
      <Alert>{overviewError ?? useCasesError}</Alert>
      {tenant && can("admin") && useCases && overview && <Onboarding tenantId={tenant.id} useCases={useCases} total={overview.total} />}
      <LoadRegion data={overview} error={overviewError} label="Übersicht" skeleton={(
        <div className="today">
          <div className="today-main"><Bone w={70} h={60} r={8} /><Bone w="55%" h={18} /></div>
          <div className="today-side stack tight">{[0, 1, 2].map((i) => <div key={i}><Bone w="40%" /><Bone w={28} /></div>)}</div>
        </div>
      )}>
        {() => (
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
        )}
      </LoadRegion>
      <div className="row between" style={{ margin: "28px 0 12px" }}>
        <h2>So laufen die Anwendungsfälle</h2>
        {can("admin") && <Link className="btn ghost small" to="/usecases">Anwendungsfälle bearbeiten</Link>}
      </div>
      <div className="card flat overflow">
        {!useCases ? !useCasesError && <Loading what="Anwendungsfälle" skeleton={<SkeletonTable rows={3} cols={5} />} /> : useCases.length === 0 ? (
          <Empty title="Noch kein Anwendungsfall" action={can("admin") && <Link className="btn" to="/usecases">Anwendungsfall anlegen</Link>}>
            {can("admin") ? "Lege fest, welche Mails eingehen und was daraus ausgelesen wird." : "Sobald ein Admin einen Anwendungsfall eingerichtet hat, siehst du hier, wie er läuft."}
          </Empty>
        ) : (
          <table>
            <caption className="sr-only">Anwendungsfälle mit Vorgängen und Automatisierungsquote</caption>
            <thead><tr><th>Anwendungsfall</th><th>Vorgänge</th><th style={{ width: "30%" }}>Ohne Eingriff zugestellt</th><th>Mittlere Sicherheit</th><th><span className="sr-only">Aktionen</span></th></tr></thead>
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
                  <td style={{ textAlign: "right" }}><Link className="btn ghost small" to={`/demo?usecase=${u.id}`} aria-label={`${u.name} vorführen`}>Vorführen</Link></td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
    </>
  );
}
