// Zeigt das gemappte Payload als Datensatz, so wie er im Zielsystem ankommt.
import { formatValue } from "../api";

const isObject = (v: unknown): v is Record<string, unknown> => typeof v === "object" && v !== null && !Array.isArray(v);

function Entry({ name, value }: { name: string; value: unknown }) {
  if (isObject(value) && Object.keys(value).length) {
    return (
      <div className="group">
        <div className="rk">{name}</div>
        {Object.entries(value).map(([k, v]) => <Entry key={k} name={k} value={v} />)}
      </div>
    );
  }
  if (Array.isArray(value) && value.length && isObject(value[0])) {
    const cols = [...new Set(value.flatMap((row) => Object.keys(row as object)))];
    return (
      <div className="group" style={{ overflowX: "auto" }}>
        <div className="rk">{name}</div>
        <table className="compact">
          <thead><tr>{cols.map((c) => <th key={c}>{c}</th>)}</tr></thead>
          <tbody>{value.map((row, i) => <tr key={i}>{cols.map((c) => <td key={c}>{formatValue((row as Record<string, unknown>)[c])}</td>)}</tr>)}</tbody>
        </table>
      </div>
    );
  }
  return (
    <div className="rrow">
      <span className="rk">{name}</span>
      <span className="rv">{Array.isArray(value) ? value.map(formatValue).join(", ") || "–" : formatValue(value)}</span>
    </div>
  );
}

export function RecordView({ payload }: { payload: Record<string, unknown> }) {
  return <div className="record">{Object.entries(payload).map(([k, v]) => <Entry key={k} name={k} value={v} />)}</div>;
}
