// Bausteine des Use-Case-Editors: Feldtabelle, Prioritätsregeln, JSON-Eingabe.
import { useEffect, useState } from "react";
import type { Condition, FieldDef, FieldType, ListItemField, ListItemType, Operator, Priority, PriorityRule } from "../api";
import { PRIORITY_LABEL } from "../api";

export const FIELD_TYPES: { value: FieldType; label: string }[] = [
  { value: "string", label: "Text (kurz)" },
  { value: "text", label: "Text (lang)" },
  { value: "number", label: "Zahl" },
  { value: "integer", label: "Ganzzahl" },
  { value: "date", label: "Datum" },
  { value: "boolean", label: "Ja/Nein" },
  { value: "enum", label: "Auswahl" },
  { value: "email", label: "E-Mail" },
  { value: "phone", label: "Telefon" },
  { value: "list", label: "Liste (Positionen)" },
];
const ITEM_TYPES: ListItemType[] = ["string", "number", "integer", "boolean", "date", "enum"];
const OPERATORS: { value: Operator; label: string }[] = [
  { value: "eq", label: "=" }, { value: "ne", label: "≠" }, { value: "gt", label: ">" }, { value: "gte", label: "≥" },
  { value: "lt", label: "<" }, { value: "lte", label: "≤" }, { value: "in", label: "ist eins von" },
  { value: "not_in", label: "ist keins von" }, { value: "contains", label: "enthält" },
  { value: "exists", label: "ist vorhanden" }, { value: "missing", label: "fehlt" },
];
export const PRIORITIES: Priority[] = ["low", "medium", "high", "urgent"];
export const MAX_FIELDS = 25;

/** Feldnamen aus einer Beschriftung ableiten: „Schadenhöhe in €“ → schadenhoehe_in */
export function toKey(label: string): string {
  return label.toLowerCase()
    .replace(/ä/g, "ae").replace(/ö/g, "oe").replace(/ü/g, "ue").replace(/ß/g, "ss")
    .replace(/[^a-z0-9]+/g, "_").replace(/^_+|_+$/g, "").replace(/^(\d)/, "f_$1").slice(0, 48);
}

const csv = (list?: string[]) => (list ?? []).join(", ");
const fromCsv = (raw: string) => raw.split(",").map((s) => s.trim()).filter(Boolean);

export function FieldTable({ fields, onChange, reserved = [] }: { fields: FieldDef[]; onChange: (f: FieldDef[]) => void; reserved?: string[] }) {
  const [open, setOpen] = useState<number | null>(null);
  const update = (i: number, patch: Partial<FieldDef>) => onChange(fields.map((f, j) => (j === i ? { ...f, ...patch } : f)));
  const remove = (i: number) => onChange(fields.filter((_, j) => j !== i));
  const move = (i: number, d: number) => {
    const next = [...fields];
    const [item] = next.splice(i, 1);
    next.splice(i + d, 0, item);
    onChange(next);
  };
  const add = () => {
    onChange([...fields, { name: `feld_${fields.length + 1}`, label: "", type: "string" }]);
    setOpen(fields.length);
  };
  const names = fields.map((f) => f.name);

  return (
    <div className="stack">
      <div style={{ overflowX: "auto" }}>
      <table className="fieldtable">
        <colgroup><col style={{ width: "24%" }} /><col style={{ width: "18%" }} /><col style={{ width: 150 }} /><col style={{ width: 56 }} /><col /><col style={{ width: 150 }} /></colgroup>
        <thead><tr><th>Beschriftung</th><th>Name</th><th>Typ</th><th>Pflicht</th><th>Beschreibung für das Modell</th><th /></tr></thead>
        <tbody>
          {fields.map((f, i) => {
            const dup = names.indexOf(f.name) !== i || reserved.includes(f.name);
            return [
              <tr key={`r${i}`}>
                <td><input value={f.label ?? ""} placeholder="Beschriftung" onChange={(e) => {
                  const label = e.target.value;
                  const auto = !f.label || toKey(f.label) === f.name || /^feld_\d+$/.test(f.name);
                  update(i, auto ? { label, name: toKey(label) || f.name } : { label });
                }} /></td>
                <td><input className="mono" value={f.name} style={dup ? { borderColor: "var(--err)" } : undefined} title={dup ? "Name doppelt oder reserviert" : undefined}
                  onChange={(e) => update(i, { name: e.target.value })} /></td>
                <td>
                  <select value={f.type} onChange={(e) => {
                    const type = e.target.value as FieldType;
                    update(i, {
                      type,
                      enum_values: type === "enum" ? f.enum_values ?? [] : [],
                      item_fields: type === "list" ? f.item_fields?.length ? f.item_fields : [{ name: "bezeichnung", type: "string" }] : [],
                    });
                    if (type === "enum" || type === "list") setOpen(i);
                  }}>
                    {FIELD_TYPES.map((t) => <option key={t.value} value={t.value}>{t.label}</option>)}
                  </select>
                </td>
                <td style={{ textAlign: "center" }}><input type="checkbox" checked={!!f.required} onChange={(e) => update(i, { required: e.target.checked })} /></td>
                <td><input value={f.description ?? ""} placeholder="z. B. Format VS-123456" onChange={(e) => update(i, { description: e.target.value })} /></td>
                <td className="actions">
                  <button className="btn ghost small" title="Mehr" onClick={() => setOpen(open === i ? null : i)}>{open === i ? "▴" : "▾"}</button>
                  <button className="btn ghost small" disabled={i === 0} onClick={() => move(i, -1)} title="Nach oben">↑</button>
                  <button className="btn ghost small" disabled={i === fields.length - 1} onClick={() => move(i, 1)} title="Nach unten">↓</button>
                  <button className="btn danger small" onClick={() => remove(i)} title="Entfernen">✕</button>
                </td>
              </tr>,
              open === i && (
                <tr key={`d${i}`}>
                  <td colSpan={6}>
                    <div className="subtable stack">
                      {f.type === "enum" && (
                        <label className="field">Erlaubte Werte (mit Komma getrennt)
                          <input defaultValue={csv(f.enum_values)} onBlur={(e) => update(i, { enum_values: fromCsv(e.target.value) })} placeholder="wasser, feuer, sturm" />
                        </label>
                      )}
                      {f.type === "list" && <ItemFields items={f.item_fields ?? []} onChange={(items) => update(i, { item_fields: items })} />}
                      <label className="field">Beispiel (optional, hilft dem Modell)
                        <input value={f.example ?? ""} onChange={(e) => update(i, { example: e.target.value || null })} />
                      </label>
                    </div>
                  </td>
                </tr>
              ),
            ];
          })}
        </tbody>
      </table>
      </div>
      <div className="row between">
        <button className="btn ghost small" onClick={add} disabled={fields.length >= MAX_FIELDS}>+ Feld</button>
        <span className="small faint">{fields.length} von höchstens {MAX_FIELDS} Feldern</span>
      </div>
    </div>
  );
}

function ItemFields({ items, onChange }: { items: ListItemField[]; onChange: (i: ListItemField[]) => void }) {
  const update = (i: number, patch: Partial<ListItemField>) => onChange(items.map((f, j) => (j === i ? { ...f, ...patch } : f)));
  return (
    <div className="stack tight">
      <div className="section-title">Spalten jeder Position</div>
      {items.map((item, i) => (
        <div key={i} className="row" style={{ flexWrap: "nowrap" }}>
          <input className="mono" style={{ width: 170 }} value={item.name} onChange={(e) => update(i, { name: e.target.value })} />
          <select style={{ width: 120 }} value={item.type} onChange={(e) => update(i, { type: e.target.value as ListItemType })}>
            {ITEM_TYPES.map((t) => <option key={t} value={t}>{FIELD_TYPES.find((x) => x.value === t)?.label ?? t}</option>)}
          </select>
          {item.type === "enum" ? (
            <input defaultValue={csv(item.enum_values)} placeholder="Werte, mit Komma" onBlur={(e) => update(i, { enum_values: fromCsv(e.target.value) })} />
          ) : (
            <input value={item.description ?? ""} placeholder="Beschreibung" onChange={(e) => update(i, { description: e.target.value })} />
          )}
          <button className="btn danger small" onClick={() => onChange(items.filter((_, j) => j !== i))}>✕</button>
        </div>
      ))}
      <div><button className="btn ghost small" onClick={() => onChange([...items, { name: `spalte_${items.length + 1}`, type: "string" }])}>+ Spalte</button></div>
    </div>
  );
}

function parseValue(raw: string, op: Operator): unknown {
  if (op === "exists" || op === "missing") return null;
  if (op === "in" || op === "not_in") return fromCsv(raw).map((v) => (v !== "" && !isNaN(Number(v)) ? Number(v) : v));
  if (raw.trim() !== "" && !isNaN(Number(raw))) return Number(raw);
  if (raw === "true" || raw === "false") return raw === "true";
  return raw;
}
const showValue = (v: unknown) => (Array.isArray(v) ? v.join(", ") : v === null || v === undefined ? "" : String(v));

export function RuleEditor({ rules, onChange, fieldNames }: { rules: PriorityRule[]; onChange: (r: PriorityRule[]) => void; fieldNames: string[] }) {
  const options = ["category", "confidence", ...fieldNames];
  const update = (i: number, patch: Partial<PriorityRule>) => onChange(rules.map((r, j) => (j === i ? { ...r, ...patch } : r)));
  const updateCond = (i: number, c: number, patch: Partial<Condition>) =>
    update(i, { when: rules[i].when.map((x, k) => (k === c ? { ...x, ...patch } : x)) });

  return (
    <div className="stack">
      {rules.length === 0 && <p className="small muted">Keine Regeln. Es gilt die Standard-Priorität.</p>}
      {rules.map((rule, i) => (
        <div key={i} className="subtable stack tight">
          <div className="row">
            <b className="small">Regel {i + 1}: Priorität</b>
            <select className="inline" style={{ width: "auto" }} value={rule.priority} onChange={(e) => update(i, { priority: e.target.value as Priority })}>
              {PRIORITIES.map((p) => <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>)}
            </select>
            <span className="small muted">wenn alle Bedingungen zutreffen</span>
            <input className="inline grow" value={rule.note ?? ""} placeholder="Notiz (optional)" onChange={(e) => update(i, { note: e.target.value })} />
            <button className="btn danger small" onClick={() => onChange(rules.filter((_, j) => j !== i))}>✕</button>
          </div>
          {rule.when.map((cond, c) => (
            <div key={c} className="row" style={{ flexWrap: "nowrap", paddingLeft: 12 }}>
              <select className="inline" style={{ width: 200 }} value={cond.field} onChange={(e) => updateCond(i, c, { field: e.target.value })}>
                {!options.includes(cond.field) && <option value={cond.field}>{cond.field}</option>}
                {options.map((o) => <option key={o} value={o}>{o === "category" ? "Kategorie" : o === "confidence" ? "Sicherheit" : o}</option>)}
              </select>
              <select className="inline" style={{ width: 140 }} value={cond.op} onChange={(e) => {
                const op = e.target.value as Operator;
                updateCond(i, c, { op, value: parseValue(showValue(cond.value), op) });
              }}>
                {OPERATORS.map((o) => <option key={o.value} value={o.value}>{o.label}</option>)}
              </select>
              {cond.op !== "exists" && cond.op !== "missing" && (
                <input className="inline" key={`${i}-${c}-${cond.op}`} defaultValue={showValue(cond.value)} placeholder="Wert"
                  onBlur={(e) => updateCond(i, c, { value: parseValue(e.target.value, cond.op) })} />
              )}
              <button className="btn ghost small" onClick={() => update(i, { when: rule.when.filter((_, k) => k !== c) })}>✕</button>
            </div>
          ))}
          <div style={{ paddingLeft: 12 }}>
            <button className="btn ghost small" onClick={() => update(i, { when: [...rule.when, { field: fieldNames[0] ?? "category", op: "eq", value: "" }] })}>+ Bedingung</button>
          </div>
        </div>
      ))}
      <div className="row between">
        <button className="btn ghost small" onClick={() => onChange([...rules, { priority: "high", when: [{ field: fieldNames[0] ?? "category", op: "gte", value: 0 }] }])}>+ Regel</button>
        {rules.length > 1 && <span className="small faint">Die erste zutreffende Regel gewinnt.</span>}
      </div>
    </div>
  );
}

/** Textarea für JSON. Gibt nur gültiges JSON nach außen, zeigt sonst den Fehler. */
export function JsonInput({ value, onChange, rows = 14, allowNull = false }: { value: unknown; onChange: (v: any) => void; rows?: number; allowNull?: boolean }) {
  const [text, setText] = useState(() => (value === null || value === undefined ? "" : JSON.stringify(value, null, 2)));
  const [error, setError] = useState<string | null>(null);
  const serialized = value === null || value === undefined ? "" : JSON.stringify(value, null, 2);
  useEffect(() => {
    // Von außen geändert (z. B. Version geladen): übernehmen, wenn der Text nicht gerade ungültig ist
    setText((current) => {
      try {
        const parsed = current.trim() ? JSON.parse(current) : null;
        return JSON.stringify(parsed, null, 2) === serialized || (!current.trim() && !serialized) ? current : serialized;
      } catch {
        return current;
      }
    });
  }, [serialized]);
  return (
    <div className="stack tight">
      <textarea className="code" rows={rows} value={text} spellCheck={false} onChange={(e) => {
        setText(e.target.value);
        if (!e.target.value.trim() && allowNull) { setError(null); onChange(null); return; }
        try { onChange(JSON.parse(e.target.value)); setError(null); } catch (err) { setError((err as Error).message); }
      }} />
      {error && <span className="small" style={{ color: "var(--err)" }}>Kein gültiges JSON: {error}</span>}
    </div>
  );
}
