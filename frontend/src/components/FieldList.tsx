// Felder eines Ergebnisses mit Wert, Beleg und Sicherheit; optional bearbeitbar (Prüfung).
import type { FieldDef, FieldResult } from "../api";
import { formatValue } from "../api";
import { ConfidenceBar } from "./ui";

interface Props {
  fields: Record<string, FieldResult>;
  defs?: FieldDef[];
  active?: string | null;
  onSelect?: (name: string) => void;
  edits?: Record<string, unknown>;
  onEdit?: (name: string, value: unknown) => void;
}

function toInput(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value, null, 1);
  return String(value);
}

function fromInput(def: FieldDef | undefined, raw: string): unknown {
  if (raw.trim() === "") return null;
  if (def?.type === "list") {
    try { return JSON.parse(raw); } catch { return raw; }
  }
  if (def?.type === "boolean") return raw === "true";
  return raw;
}

export function FieldList({ fields, defs = [], active, onSelect, edits, onEdit }: Props) {
  const byName = new Map(defs.map((d) => [d.name, d]));
  const order = [...defs.map((d) => d.name).filter((n) => n in fields), ...Object.keys(fields).filter((n) => !byName.has(n))];
  if (!order.length) return <p className="muted">Keine Felder.</p>;
  return (
    <div className="fields">
      {order.map((name) => {
        const field = fields[name];
        const def = byName.get(name);
        const edited = edits && name in edits;
        const value = edited ? edits![name] : field.value;
        const missing = field.required && (value === null || value === undefined || value === "");
        return (
          <div key={name} className={`frow ${active === name ? "active" : ""}`} onClick={() => onSelect?.(name)}>
            <div className="name">
              {def?.label || name}
              {field.required && <span style={{ color: "var(--co)" }}> *</span>}
              <small>{name}</small>
            </div>
            <div>
              {onEdit ? (
                def?.type === "enum" ? (
                  <select value={toInput(value)} onChange={(e) => onEdit(name, fromInput(def, e.target.value))} onClick={(e) => e.stopPropagation()}>
                    <option value="">–</option>
                    {def.enum_values?.map((v) => <option key={v} value={v}>{v}</option>)}
                  </select>
                ) : def?.type === "list" || def?.type === "text" ? (
                  <textarea className={def.type === "list" ? "code" : ""} rows={def.type === "list" ? 5 : 2} value={toInput(value)}
                    onChange={(e) => onEdit(name, fromInput(def, e.target.value))} onClick={(e) => e.stopPropagation()} />
                ) : (
                  <input value={toInput(value)} type={def?.type === "date" ? "date" : "text"}
                    onChange={(e) => onEdit(name, fromInput(def, e.target.value))} onClick={(e) => e.stopPropagation()} />
                )
              ) : (
                <div className="val">
                  {Array.isArray(value) && value.length && typeof value[0] === "object" ? (
                    <table className="compact">
                      <thead><tr>{Object.keys(value[0] as object).map((k) => <th key={k}>{k}</th>)}</tr></thead>
                      <tbody>{(value as Record<string, unknown>[]).map((row, i) => (
                        <tr key={i}>{Object.keys(value[0] as object).map((k) => <td key={k}>{formatValue(row[k])}</td>)}</tr>
                      ))}</tbody>
                    </table>
                  ) : formatValue(value)}
                </div>
              )}
              {field.evidence && <div className="ev">„{field.evidence}“{!field.evidence_found && field.value != null && <span className="badge warn" style={{ marginLeft: 6 }}>Beleg nicht in der Mail</span>}</div>}
              <div className="row" style={{ gap: 4, marginTop: 3 }}>
                {missing && <span className="badge co">fehlt</span>}
                {!field.valid && <span className="badge err">{field.error ?? "ungültig"}</span>}
                {(field.corrected || edited) && <span className="badge vi">korrigiert</span>}
              </div>
            </div>
            <ConfidenceBar value={edited ? 1 : field.confidence} />
          </div>
        );
      })}
    </div>
  );
}
