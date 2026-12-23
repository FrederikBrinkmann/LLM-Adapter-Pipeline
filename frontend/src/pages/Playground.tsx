import { useEffect, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { get, post, type DryRunResult, type ModelInfo, type Sample, type UseCase, type UseCaseConfig } from "../api";
import { useAuth } from "../auth";
import { Flow, fieldDefs } from "../components/Flow";
import { Alert, Empty, Loading, PageHead, useAction, useLoad } from "../components/ui";

interface Props {
  useCaseId?: number;
  /** Konfiguration für Feldnamen; mit embedded wird genau dieser (ungespeicherte) Stand getestet */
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
  const [tested, setTested] = useState("");
  const action = useAction();

  useEffect(() => { setResult(null); setText(""); setSubject(""); setSender(""); }, [useCaseId]);

  const run = async (mail: { text: string; subject: string; sender: string }) => {
    if (!useCaseId) return;
    const res = await action.run(() => post<DryRunResult>(`/usecases/${useCaseId}/dry-run`, {
      text: mail.text, subject: mail.subject || null, sender_email: mail.sender || null,
      model_id: modelId || null, config: embedded ? config ?? null : null,
    }));
    if (res) { setResult(res); setTested(JSON.stringify(config)); }
  };
  const loadSample = (index: number) => {
    const s = samples?.[index];
    if (!s) return;
    setText(s.text); setSubject(s.subject); setSender(s.sender_email);
    void run({ text: s.text, subject: s.subject, sender: s.sender_email });
  };

  const r = result?.result ?? null;
  const stale = embedded && result && tested !== JSON.stringify(config);

  return (
    <div className="stack">
      <div className="row">
        <select aria-label="Beispielmail" style={{ width: "auto", maxWidth: "100%" }} value="" onChange={(e) => e.target.value !== "" && loadSample(Number(e.target.value))} disabled={!samples?.length || action.busy}>
          <option value="">{samples && !samples.length ? "Keine Beispielmails" : "Beispielmail auswerten …"}</option>
          {samples?.map((s, i) => <option key={i} value={i}>{s.title}</option>)}
        </select>
        <select aria-label="Sprachmodell" style={{ width: "auto", maxWidth: "100%" }} value={modelId} onChange={(e) => setModelId(e.target.value)}>
          <option value="">Modell des Anwendungsfalls</option>
          {models?.map((m) => <option key={m.model_id} value={m.model_id} disabled={m.allowed === false}>{m.display_name}{m.experimental ? " (experimentell)" : ""}{m.allowed === false ? " (außerhalb der EU, nicht freigegeben)" : ""}</option>)}
        </select>
        <button className="btn primary" onClick={() => void run({ text, subject, sender })} disabled={!useCaseId || !text.trim() || action.busy}>
          {action.busy ? <><span className="spinner" /> Wertet aus …</> : result ? "Neu auswerten" : "Auswerten"}
        </button>
      </div>
      <Alert>{action.error}</Alert>
      {stale && <Alert kind="info">Du hast seit dem letzten Test etwas geändert. „Neu auswerten“ zeigt das Ergebnis mit dem aktuellen Stand.</Alert>}
      <Flow
        compact={embedded}
        text={r?.text ?? text} subject={subject} sender={sender} result={r} defs={fieldDefs(config, r?.category)}
        payload={result?.payload} mappingError={result?.mapping_error}
        mailSlot={result ? undefined : (
          <div className="stack">
            <label className="field">Absender<input value={sender} onChange={(e) => setSender(e.target.value)} placeholder="kunde@example.org" /></label>
            <label className="field">Betreff<input value={subject} onChange={(e) => setSubject(e.target.value)} /></label>
            <label className="field">Text<textarea rows={embedded ? 8 : 13} value={text} onChange={(e) => setText(e.target.value)} placeholder="Mailtext hier einfügen" /></label>
          </div>
        )}
        mailFoot={result && <button className="btn ghost small" onClick={() => setResult(null)}>Mail bearbeiten</button>}
        placeholder={<p className="muted">Wähle oben eine Beispielmail oder füge eine eigene ein. Hier erscheinen dann die erkannten Angaben mit ihrer Fundstelle.</p>}
      />
    </div>
  );
}

export default function Playground() {
  const { can } = useAuth();
  const [params, setParams] = useSearchParams();
  const { data: useCases, error } = useLoad(() => get<UseCase[]>("/usecases"), []);
  const selected = Number(params.get("usecase")) || useCases?.[0]?.id;
  const { data: detail } = useLoad(() => (selected ? get<UseCase>(`/usecases/${selected}`) : Promise.resolve(null)), [selected]);

  if (error) return <Alert>{error}</Alert>;
  if (!useCases) return <Loading />;
  return (
    <>
      <PageHead title="Ausprobieren" sub="Eine Mail auswerten lassen, ohne dass etwas gespeichert oder verschickt wird.">
        {useCases.length > 0 && (
          <select aria-label="Anwendungsfall" value={selected ?? ""} onChange={(e) => setParams({ usecase: e.target.value })} style={{ width: "auto" }}>
            {useCases.map((u) => <option key={u.id} value={u.id}>{u.name}</option>)}
          </select>
        )}
        {selected && can("admin") && <Link className="btn ghost" to={`/usecases/${selected}`}>Anwendungsfall bearbeiten</Link>}
      </PageHead>
      {useCases.length === 0
        ? <div className="card"><Empty title="Noch kein Anwendungsfall">Lege zuerst unter „Anwendungsfälle“ fest, was aus den Mails ausgelesen werden soll.</Empty></div>
        : <PlaygroundPanel useCaseId={selected} config={detail?.config} />}
    </>
  );
}
