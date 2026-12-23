// Vorführmodus: eine Beispielmail Schritt für Schritt durch die Pipeline, dann echt ins System.
import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { appUrl, get, post, type Connector, type DryRunResult, type JobDetail, type Sample, type UseCase } from "../api";
import { fieldOrder } from "../components/FieldList";
import { Flow, fieldDefs } from "../components/Flow";
import { AsyncButton } from "../components/motion";
import { Alert, Loading, useAction, useLoad } from "../components/ui";

const STEP_MS = 420;
const FINAL = ["delivered", "needs_review", "failed", "rejected"];
// Das Demo-Zielsystem liegt im selben Container unter <Basis>/ziel/
const TARGET_URL: string = appUrl("ziel/");

export default function Demo() {
  const [params, setParams] = useSearchParams();
  const { data: useCases, error } = useLoad(() => get<UseCase[]>("/usecases"), []);
  const useCaseId = Number(params.get("usecase")) || useCases?.[0]?.id;
  const { data: useCase } = useLoad(() => (useCaseId ? get<UseCase>(`/usecases/${useCaseId}`) : Promise.resolve(null)), [useCaseId]);
  const { data: samples } = useLoad(() => (useCaseId ? get<Sample[]>(`/usecases/${useCaseId}/samples`) : Promise.resolve([])), [useCaseId]);
  const { data: connectors } = useLoad(() => get<Connector[]>("/connectors").catch(() => []), []);

  const [index, setIndex] = useState<number | null>(null);
  const [dry, setDry] = useState<DryRunResult | null>(null);
  const [revealed, setRevealed] = useState<string[]>([]);
  const [done, setDone] = useState(false);
  const [job, setJob] = useState<JobDetail | null>(null);
  const timers = useRef<number[]>([]);
  const run = useRef(0);
  const evaluate = useAction();
  const send = useAction();

  const reset = useCallback(() => {
    run.current += 1;
    timers.current.forEach((t) => window.clearTimeout(t));
    timers.current = [];
    setDry(null); setRevealed([]); setDone(false); setJob(null);
  }, []);
  useEffect(() => reset, [reset]);
  useEffect(() => { reset(); setIndex(null); }, [useCaseId, reset]);

  // Vor dem ersten Klick liegt die erste Mail schon bereit
  const started = index !== null;
  const sample = samples?.[index ?? 0] ?? null;

  const play = async (i: number) => {
    const s = samples?.[i];
    if (!s || !useCaseId) return;
    reset();
    evaluate.setError(null); send.setError(null);
    const mine = run.current;
    setIndex(i);
    const res = await evaluate.run(() => post<DryRunResult>(`/usecases/${useCaseId}/dry-run`, {
      text: s.text, subject: s.subject, sender_email: s.sender_email, sender_name: s.sender_name,
    }));
    if (!res || mine !== run.current) return;
    const order = fieldOrder(res.result.fields, fieldDefs(useCase?.config, res.result.category));
    setDry(res);
    if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) { setRevealed(order); setDone(true); return; }
    order.forEach((_, n) => timers.current.push(window.setTimeout(() => setRevealed(order.slice(0, n + 1)), 500 + n * STEP_MS)));
    timers.current.push(window.setTimeout(() => setDone(true), 700 + order.length * STEP_MS));
  };
  const skip = () => {
    if (!dry) return;
    timers.current.forEach((t) => window.clearTimeout(t));
    setRevealed(fieldOrder(dry.result.fields, fieldDefs(useCase?.config, dry.result.category)));
    setDone(true);
  };

  const ingest = async () => {
    if (!sample || !useCaseId) return;
    const mine = run.current;
    const res = await send.run(async () => {
      const { job_id } = await post<{ job_id: number }>("/ingest", {
        use_case: useCaseId, text: sample.text, subject: sample.subject, sender_email: sample.sender_email, sender_name: sample.sender_name,
      });
      return get<JobDetail>(`/jobs/${job_id}`);
    });
    if (res && mine === run.current) setJob(res);
  };
  useEffect(() => {
    if (!job || FINAL.includes(job.status)) return;
    const mine = run.current;
    const timer = window.setTimeout(() => {
      get<JobDetail>(`/jobs/${job.id}`).then((next) => mine === run.current && setJob(next)).catch((e) => send.setError(String(e.message ?? e)));
    }, 1000);
    return () => window.clearTimeout(timer);
  }, [job]); // eslint-disable-line react-hooks/exhaustive-deps

  const result = dry?.result ?? null;
  const category = useCase?.config?.categories.find((c) => c.key === result?.category);
  const targets = connectors?.filter((c) => category?.connector_ids?.includes(c.id)) ?? [];
  const reference = job?.deliveries.find((d) => d.external_reference)?.external_reference;

  return (
    <div className="stage">
      <header className="stage-bar">
        <Link to="/" className="logo"><i />Inbound Lab</Link>
        <select aria-label="Anwendungsfall" value={useCaseId ?? ""} onChange={(e) => setParams({ usecase: e.target.value })}>
          {useCases?.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
        <span className="grow" />
        <Link className="btn ghost small" to="/">Vorführung beenden</Link>
      </header>
      <div className="stage-body">
        <nav className="samples" aria-label="Beispielmails">
          <span className="label">Beispielmails</span>
          {!samples && <Loading />}
          {samples?.length === 0 && <p className="small muted">Dieser Anwendungsfall hat keine Beispielmails. Unter <Link to={`/playground?usecase=${useCaseId}`}>Ausprobieren</Link> kannst du eigene einfügen.</p>}
          {samples?.map((s, i) => (
            <button key={i} className={i === index ? "active" : ""} aria-pressed={i === index} onClick={() => void play(i)}>
              {s.title}<small>{s.sender_name || s.sender_email}</small>
            </button>
          ))}
        </nav>
        <main style={{ minWidth: 0 }}>
          <div className="stage-intro">
            <h1>{started && sample ? sample.title : "Aus einer Mail wird ein fertiger Vorgang"}</h1>
            {!started && <p>Wähle eine Mail. Du siehst, welche Angaben erkannt werden, wo sie in der Mail stehen und was im Zielsystem ankommt.</p>}
          </div>
          <Alert>{error ?? evaluate.error ?? send.error}</Alert>
          {sample && (
            <Flow
              text={result?.text ?? sample.text} subject={sample.subject} sender={`${sample.sender_name} <${sample.sender_email}>`}
              result={result} defs={fieldDefs(useCase?.config, result?.category)} payload={dry?.payload} mappingError={done ? dry?.mapping_error : null}
              target={done && targets.length ? targets.map((t) => t.name).join(", ") : undefined}
              revealed={done ? undefined : revealed} showTarget={done}
              placeholder={evaluate.busy ? <Loading label="Liest die Mail …" /> : (
                <div className="stack" style={{ alignItems: "flex-start" }}>
                  <p className="muted">Hier erscheinen gleich die Angaben aus der Mail.</p>
                  <button className="btn primary" onClick={() => void play(index ?? 0)}>Mail auswerten</button>
                </div>
              )}
              mailFoot={dry && (done
                ? <button className="btn ghost small" onClick={() => void play(index!)}>Noch einmal abspielen</button>
                : <button className="btn ghost small" onClick={skip}>Überspringen</button>)}
              targetFoot={done && (
                !job ? <AsyncButton className="btn primary" action={send} onClick={ingest} pendingLabel="Wird eingeliefert …" successLabel="Eingeliefert">Ins System schicken</AsyncButton> : (
                  <div className="send-state" role="status">
                    {!FINAL.includes(job.status) && <Loading label={job.status === "delivering" || job.status === "ready" ? "Wird zugestellt …" : "Wird verarbeitet …"} />}
                    {job.status === "delivered" && <>
                      <span className="badge ok"><span className="dot" />Angekommen{reference ? ` als ${reference}` : ""}</span>
                      {targets.some((t) => t.type === "demo") && <a className="btn ghost small" href={TARGET_URL} target="_blank" rel="noreferrer">Zielsystem öffnen</a>}
                    </>}
                    {job.status === "needs_review" && <>
                      <span className="badge co"><span className="dot" />Wartet auf Prüfung</span>
                      <Link className="btn small" to={`/inbox/${job.id}`}>Jetzt prüfen</Link>
                    </>}
                    {["failed", "rejected"].includes(job.status) && <>
                      <span className="badge err"><span className="dot" />Fehlgeschlagen</span>
                      <Link className="btn ghost small" to={`/inbox/${job.id}`}>Fehler ansehen</Link>
                    </>}
                  </div>
                )
              )}
            />
          )}
        </main>
      </div>
    </div>
  );
}
