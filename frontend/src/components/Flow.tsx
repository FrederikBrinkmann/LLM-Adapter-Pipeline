// Der Durchlauf: Mail → Erkannt → Zielsystem. Ein Feld zeigt per Linie auf seine Belegstelle in der Mail.
import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import type { AnalysisResult, FieldDef, UseCaseConfig } from "../api";
import { FieldList } from "./FieldList";
import { MailView } from "./MailView";
import { RecordView } from "./RecordView";
import { Alert, Json, PriorityBadge, ReasonBadges } from "./ui";

type Column = "mail" | "fields" | "target";

export function fieldDefs(config: UseCaseConfig | null | undefined, category: string | null | undefined): FieldDef[] {
  return [...(config?.common_fields ?? []), ...(config?.categories.find((c) => c.key === category)?.fields ?? [])];
}

interface Props {
  text: string;
  subject?: string | null;
  sender?: string | null;
  result: AnalysisResult | null;
  defs: FieldDef[];
  payload?: Record<string, unknown> | null;
  mappingError?: string | null;
  /** Name des Zielsystems */
  target?: ReactNode;
  edits?: Record<string, unknown>;
  onEdit?: (name: string, value: unknown) => void;
  /** Vorführmodus: nur diese Felder sind schon erkannt */
  revealed?: string[];
  showTarget?: boolean;
  /** Ersetzt den Mailtext, z. B. durch ein Eingabeformular */
  mailSlot?: ReactNode;
  mailFoot?: ReactNode;
  /** Steht über den Feldern, statt der Bewertung */
  fieldsHead?: ReactNode;
  fieldsFoot?: ReactNode;
  targetFoot?: ReactNode;
  placeholder?: ReactNode;
  /** Ersetzt die Bewertung bei abgeschlossenen Vorgängen */
  verdict?: string;
  compact?: boolean;
}

export function Verdict({ result, label }: { result: AnalysisResult; label?: string }) {
  const review = !label && result.review_reasons.length > 0;
  return (
    <div className={`verdict ${review ? "review" : "ok"}`}>
      <span className="sym" aria-hidden>{review ? "!" : "✓"}</span>
      <div>
        <b>{label ?? (review ? "Ein Mensch schaut drüber" : "Sicher erkannt, geht direkt ins Zielsystem")}</b>
        {review && <div style={{ marginTop: 4 }}><ReasonBadges reasons={result.review_reasons} /></div>}
      </div>
    </div>
  );
}

export function Flow(props: Props) {
  const { text, subject, sender, result, defs, payload, mappingError, target, edits, onEdit, revealed, showTarget = true } = props;
  const [hover, setHover] = useState<string | null>(null);
  const [pinned, setPinned] = useState<string | null>(null);
  const [column, setColumn] = useState<Column>("mail");
  const [asJson, setAsJson] = useState(false);
  const [line, setLine] = useState<{ d: string; x: number; y: number } | null>(null);
  const root = useRef<HTMLDivElement>(null);
  const active = hover ?? pinned;

  useEffect(() => { setPinned(null); setHover(null); }, [result]);
  // Auf schmalen Bildschirmen nach dem Auswerten direkt zu den Feldern
  useEffect(() => { setColumn(result ? "fields" : "mail"); }, [result === null]); // eslint-disable-line react-hooks/exhaustive-deps

  const measure = useCallback(() => {
    const box = root.current;
    if (!box || !active) { setLine(null); return; }
    const key = CSS.escape(active);
    const mark = box.querySelector<HTMLElement>(`mark[data-field="${key}"]`);
    const row = box.querySelector<HTMLElement>(`.frow[data-field="${key}"]`);
    if (!mark || !row) { setLine(null); return; }
    const visible = (el: HTMLElement) => {
      const pane = el.closest(".flow-body")!.getBoundingClientRect();
      const r = el.getBoundingClientRect();
      return r.width > 0 && r.bottom > pane.top && r.top < pane.bottom;
    };
    if (!visible(mark) || !visible(row)) { setLine(null); return; }
    const o = box.getBoundingClientRect();
    const rects = mark.getClientRects();
    const m = rects[rects.length - 1];
    const f = row.getBoundingClientRect();
    const x1 = m.right - o.left, y1 = m.top + m.height / 2 - o.top;
    const x2 = f.left - o.left, y2 = f.top + Math.min(f.height / 2, 24) - o.top;
    const mid = (x1 + x2) / 2;
    setLine({ d: `M${x1},${y1} C${mid},${y1} ${mid},${y2} ${x2},${y2}`, x: x1, y: y1 });
  }, [active]);

  useEffect(() => {
    measure();
    const box = root.current;
    if (!box || !active) return;
    box.addEventListener("scroll", measure, true);
    window.addEventListener("resize", measure);
    return () => { box.removeEventListener("scroll", measure, true); window.removeEventListener("resize", measure); };
  }, [measure, active]);

  const toggle = (name: string) => setPinned((p) => (p === name ? null : name));
  const labels = Object.fromEntries(defs.map((d) => [d.name, d.label || d.name]));
  const cls = (c: Column) => `flow-col ${column === c ? "" : "hidden-sm"}`;
  const tabs: [Column, string][] = [["mail", "Mail"], ["fields", "Erkannt"], ["target", "Zielsystem"]];

  return (
    <div className={`flow ${props.compact ? "stacked" : ""}`} ref={root}>
      <div className="tabs flow-tabs" role="tablist">
        {tabs.map(([key, label]) => (
          <button key={key} role="tab" aria-selected={column === key} className={column === key ? "active" : ""} onClick={() => setColumn(key)}>{label}</button>
        ))}
      </div>

      <section className={cls("mail")} aria-label="Mail">
        <div className="flow-head"><h2>Mail</h2></div>
        <div className="flow-body">
          {props.mailSlot ?? (
            <MailView text={text} fields={result?.fields} active={active} onSelect={toggle} onHover={setHover}
              subject={result ? null : subject} sender={result ? null : sender} revealed={revealed} labels={labels} />
          )}
        </div>
        {props.mailFoot && <div className="flow-foot">{props.mailFoot}</div>}
      </section>

      <section className={cls("fields")} aria-label="Erkannt">
        <div className="flow-head"><h2>Erkannt</h2>{result && <span style={{ marginLeft: "auto" }}><PriorityBadge priority={result.priority} /></span>}</div>
        <div className="flow-body">
          {!result ? props.placeholder ?? <p className="muted">Noch nicht ausgewertet.</p> : (
            <>
              {props.fieldsHead ?? <div className="cat-line"><h3>{result.category_label}</h3></div>}
              {result.summary && <p className="muted" style={{ marginBottom: 14 }}>{result.summary}</p>}
              {showTarget && <Verdict result={result} label={props.verdict} />}
              <FieldList fields={result.fields} defs={defs} active={active} onSelect={toggle} onHover={setHover}
                edits={edits} onEdit={onEdit} revealed={revealed} />
            </>
          )}
        </div>
        {props.fieldsFoot && <div className="flow-foot">{props.fieldsFoot}</div>}
      </section>

      <section className={cls("target")} aria-label="Zielsystem">
        <div className="flow-head">
          <h2>Zielsystem</h2>
          {payload && showTarget && (
            <span className="seg" style={{ marginLeft: "auto" }}>
              <button className={asJson ? "" : "active"} aria-pressed={!asJson} onClick={() => setAsJson(false)}>Datensatz</button>
              <button className={asJson ? "active" : ""} aria-pressed={asJson} onClick={() => setAsJson(true)}>JSON</button>
            </span>
          )}
        </div>
        <div className="flow-body">
          {target && <p className="small muted" style={{ marginBottom: 8 }}>Geht an <span className="target-tag">{target}</span></p>}
          {mappingError ? <Alert>{mappingError}</Alert>
            : payload && showTarget ? <div className="landing">{asJson ? <Json value={payload} /> : <RecordView payload={payload} />}</div>
            : <p className="muted">Hier erscheint der Datensatz, den das Zielsystem bekommt.</p>}
        </div>
        {props.targetFoot && <div className="flow-foot">{props.targetFoot}</div>}
      </section>

      {line && (
        <svg className="flow-svg" width="100%" height="100%" aria-hidden>
          <path d={line.d} /><circle cx={line.x} cy={line.y} r="3" />
        </svg>
      )}
    </div>
  );
}
