import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import {
  formatPercent, get, post, type DryRunResult, type FieldDef, type ModelInfo, type Sample, type UseCase, type UseCaseConfig,
} from "../api";
import { FieldList } from "../components/FieldList";
import { MailView } from "../components/MailView";
import { Alert, Json, Loading, PageHead, PriorityBadge, ReasonBadges, Tabs, useAction, useLoad } from "../components/ui";

interface Props {
  /** Im Editor: ungespeicherte Konfiguration testen */
  useCaseId?: number;
  config?: UseCaseConfig;
  embedded?: boolean;
}

export function PlaygroundPanel({ useCaseId, config, embedded }: Props) {
  const { data: models } = useLoad(() => get<ModelInfo[]>("/models"), []);
  const { data: samples } = useLoad(() => (useCaseId ? get<Sample[]>(`/usecases/${useCaseId}/samples`) : Promise.resolve([])), [useCaseId]);
  const [text, setText] = useState("");
  const [subject, setSubject] = useState("");
  const [sender, setSender] = useState("");
  const [modelId, setModelId] = useState("");
  const [result, setResult] = useState<DryRunResult | null>(null);
  const [active, setActive] = useState<string | null>(null);
  const [tab, setTab] = useState<"fields" | "payload" | "raw">("fields");
  const action = useAction();

  useEffect(() => { setResult(null); }, [useCaseId]);

  const loadSample = (index: number) => {
    const s = samples?.[index];
    if (!s) return;
    setText(s.text);
    setSubject(s.subject);
    setSender(s.sender_email);
    setResult(null);
  };

  const run = async () => {
    if (!useCaseId) return;
    const res = await action.run(() => post<DryRunResult>(`/usecases/${useCaseId}/dry-run`, {
      text, subject: subject || null, sender_email: sender || null, model_id: modelId || null, config: embedded ? config ?? null : null,
    }));
    if (res) { setResult(res); setActive(null); }
  };

  const cfg = config;
  const r = result?.result;
  const category = cfg?.categories.find((c) => c.key === r?.category);
  const defs: FieldDef[] = [...(cfg?.common_fields ?? []), ...(category?.fields ?? [])];

  return (
    <div className="split">
      <div className="card stack">
        <div className="row between">
          <h2>E-Mail</h2>
          {samples && samples.length > 0 && (
            <select className="inline" style={{ width: "auto" }} value="" onChange={(e) => loadSample(Number(e.target.value))}>
              <option value="">Beispiel laden …</option>
              {samples.map((s, i) => <option key={i} value={i}>{s.title}</option>)}
            </select>
          )}
        </div>
        {result ? (
          <>
            <MailView text={r?.text ?? text} fields={r?.fields} active={active} onSelect={setActive} subject={subject} sender={sender} />
            <div className="row"><button className="btn ghost small" onClick={() => setResult(null)}>Mail bearbeiten</button></div>
          </>
        ) : (
          <>
            <div className="grid2">
              <label className="field">Absender<input value={sender} onChange={(e) => setSender(e.target.value)} placeholder="kunde@example.org" /></label>
              <label className="field">Betreff<input value={subject} onChange={(e) => setSubject(e.target.value)} /></label>
            </div>
            <label className="field">Text<textarea rows={14} value={text} onChange={(e) => setText(e.target.value)} placeholder="Mailtext hier einfügen …" /></label>
          </>
        )}
        <div className="row between">
          <label className="field" style={{ minWidth: 220 }}>
            Modell
            <select value={modelId} onChange={(e) => setModelId(e.target.value)}>
              <option value="">Standard des Use-Cases</option>
              {models?.map((m) => <option key={m.model_id} value={m.model_id}>{m.display_name}{m.experimental ? " (experimentell)" : ""}</option>)}
            </select>
          </label>
          <button className="btn" onClick={() => void run()} disabled={!useCaseId || !text.trim() || action.busy} style={{ alignSelf: "flex-end" }}>
            {action.busy ? <><span className="spinner" /> Werte aus …</> : "Auswerten"}
          </button>
        </div>
        <Alert>{action.error}</Alert>
        {!embedded && <p className="small faint">Probelauf: Es wird nichts gespeichert und nichts zugestellt.</p>}
      </div>
      <div className="card">
        {!r ? (
          <div className="empty">Beispiel laden oder Mail einfügen, dann „Auswerten“. Rechts erscheinen Kategorie, Felder mit Belegstellen und das Payload fürs Zielsystem.</div>
        ) : (
          <div className="stack">
            <div className="row between">
              <div>
                <div className="small faint">Kategorie</div>
                <h2>{r.category_label}</h2>
              </div>
              <div className="row"><PriorityBadge priority={r.priority} /><span className="badge">Sicherheit {formatPercent(r.confidence)}</span></div>
            </div>
            <p>{r.summary}</p>
            {r.review_reasons.length > 0 ? (
              <div className="alert warn">Ginge in die Prüfung: <ReasonBadges reasons={r.review_reasons} /></div>
            ) : (
              <div className="alert ok">Würde ohne Eingriff ans Zielsystem gehen.</div>
            )}
            <p className="small faint">Modell {result!.model_id} · Klassifikation {formatPercent(r.classification_confidence)}{r.classification_reason ? ` · ${r.classification_reason}` : ""}</p>
            <Tabs value={tab} onChange={setTab} items={[{ key: "fields", label: "Felder" }, { key: "payload", label: "Payload" }, { key: "raw", label: "Rohdaten" }]} />
            {tab === "fields" && <FieldList fields={r.fields} defs={defs} active={active} onSelect={setActive} />}
            {tab === "payload" && (result!.mapping_error ? <Alert>{result!.mapping_error}</Alert> : <Json value={result!.payload} />)}
            {tab === "raw" && <Json value={r} />}
          </div>
        )}
      </div>
    </div>
  );
}

export default function Playground() {
  const [params, setParams] = useSearchParams();
  const { data: useCases } = useLoad(() => get<UseCase[]>("/usecases"), []);
  const selected = Number(params.get("usecase")) || useCases?.[0]?.id;
  const { data: detail } = useLoad(() => (selected ? get<UseCase>(`/usecases/${selected}`) : Promise.resolve(null)), [selected]);

  if (!useCases) return <Loading />;
  return (
    <>
      <PageHead title="Playground" sub="Eine Mail durch die Pipeline schicken und sehen, was herauskommt. Nichts wird gespeichert oder zugestellt.">
        <select value={selected ?? ""} onChange={(e) => setParams({ usecase: e.target.value })} style={{ width: "auto" }}>
          {useCases.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
        </select>
        {selected && <Link className="btn ghost" to={`/usecases/${selected}`}>Use-Case bearbeiten</Link>}
      </PageHead>
      {useCases.length === 0 ? <Alert kind="info">Noch kein Use-Case angelegt.</Alert> : <PlaygroundPanel useCaseId={selected} config={detail?.config} />}
    </>
  );
}
