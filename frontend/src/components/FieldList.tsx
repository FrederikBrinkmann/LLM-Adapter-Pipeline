// Erkannte Felder mit Wert, Beleg und Sicherheit; in der Prüfung bearbeitbar.
import type { FieldDef, FieldResult } from "../api";
import { FLAG_LABEL, formatValue } from "../api";
import { ConfidenceBar } from "./ui";

interface Props {
  fields: Record<string, FieldResult>;
  defs?: FieldDef[];
  active?: string | null;
  onSelect?: (name: string) => void;
  onHover?: (name: string | null) => void;
  edits?: Record<string, unknown>;
  onEdit?: (name: string, value: unknown) => void;
  /** Nur diese Felder zeigen (Vorführmodus); undefined = alle */
  revealed?: string[];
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

export function fieldOrder(fields: Record<string, FieldResult>, defs: FieldDef[]): string[] {
  const known = new Set(defs.map((d) => d.name));
  return [...defs.map((d) => d.name).filter((n) => n in fields), ...Object.keys(fields).filter((n) => !known.has(n))];
}

function Value({ value }: { value: unknown }) {
  if (Array.isArray(value) && value.length && typeof value[0] === "object" && value[0] !== null) {
    const cols = Object.keys(value[0] as object);
    return (
      <table className="compact" style={{ marginTop: 4, fontWeight: 400, fontSize: 13 }}>
        <thead><tr>{cols.map((k) => <th key={k}>{k}</th>)}</tr></thead>
        <tbody>{(value as Record<string, unknown>[]).map((row, i) => (
          <tr key={i}>{cols.map((k) => <td key={k}>{formatValue(row[k])}</td>)}</tr>
        ))}</tbody>
      </table>
    );
  }
  return <>{formatValue(value)}</>;
}

export function FieldList({ fields, defs = [], active, onSelect, onHover, edits, onEdit, revealed }: Props) {
  const byName = new Map(defs.map((d) => [d.name, d]));
  const order = fieldOrder(fields, defs);
  if (!order.length) return <p className="muted">Für diese Kategorie sind keine Felder festgelegt.</p>;
  return (
    <div className="fields">
      {order.map((name) => {
        const field = fields[name];
        const def = byName.get(name);
        const edited = edits && name in edits;
        const value = edited ? edits![name] : field.value;
        const isEmpty = value === null || value === undefined || value === "" || (Array.isArray(value) && !value.length);
        const missing = field.required && isEmpty;
        const linked = Boolean(field.span && field.evidence_found);
        const hidden = revealed && !revealed.includes(name);
        const isNew = revealed && revealed[revealed.length - 1] === name;
        const flags = field.flags ?? [];
        const stop = (e: { stopPropagation: () => void }) => e.stopPropagation();
        return (
          <div
            key={name}
            data-field={name}
            className={["frow", linked && "linked", active === name && "active", hidden && "hidden", isNew && "enter", flags.length > 0 && !edited && "risky"].filter(Boolean).join(" ")}
            onClick={() => linked && onSelect?.(name)}
            onMouseEnter={() => linked && onHover?.(name)}
            onMouseLeave={() => onHover?.(null)}
          >
            <div className="name">
              {def?.label || name}
              {field.required && <span className="req" title="Pflichtfeld">*</span>}
            </div>
            {onEdit ? (
              <div className="val">
                {def?.type === "enum" ? (
                  <select value={toInput(value)} onChange={(e) => onEdit(name, fromInput(def, e.target.value))} onClick={stop}>
                    <option value="">–</option>
                    {def.enum_values?.map((v) => <option key={v} value={v}>{v}</option>)}
                  </select>
                ) : def?.type === "list" || def?.type === "text" ? (
                  <textarea className={def.type === "list" ? "code" : ""} rows={def.type === "list" ? 5 : 2} value={toInput(value)}
                    onChange={(e) => onEdit(name, fromInput(def, e.target.value))} onClick={stop} />
                ) : (
                  <input value={toInput(value)} type={def?.type === "date" ? "date" : "text"}
                    aria-label={def?.label || name}
                    onChange={(e) => onEdit(name, fromInput(def, e.target.value))} onClick={stop} />
                )}
              </div>
            ) : (
              <div className={`val ${isEmpty ? "empty-val" : ""}`}>{isEmpty ? "nicht gefunden" : <Value value={value} />}</div>
            )}
            <ConfidenceBar value={edited ? 1 : field.confidence} />
            {(missing || !field.valid || field.corrected || edited || flags.length > 0 || (field.evidence && !field.evidence_found && field.value != null)) && (
              <div className="meta">
                {missing && <span className="badge co">Pflichtfeld fehlt</span>}
                {!field.valid && <span className="badge err">{field.error ?? "ungültig"}</span>}
                {!edited && flags.map((f) => <span key={f} className="badge err" title="Feste Prüfung, nicht automatisch korrigiert">{FLAG_LABEL[f] ?? f}</span>)}
                {(field.corrected || edited) && <span className="badge vi">korrigiert</span>}
                {field.evidence && !field.evidence_found && field.value != null && <span className="badge warn">Beleg nicht in der Mail</span>}
              </div>
            )}
            {field.evidence && field.evidence_found && !isEmpty && !edited && (
              <span className="evidence">Beleg in der Mail: <q>{field.evidence.length > 140 ? `${field.evidence.slice(0, 140)} …` : field.evidence}</q></span>
            )}
          </div>
        );
      })}
    </div>
  );
}
