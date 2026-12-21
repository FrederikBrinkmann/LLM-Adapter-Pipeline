import { fieldLabel, fieldValue } from "../labels";

type Plain = Record<string, unknown>;

function isPlainObject(value: unknown): value is Plain {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

/** Rekursive Darstellung beliebiger JSON-Daten als verschachtelte Definitionsliste. */
export function DataView({ value }: { value: unknown }) {
  return <Value value={value} />;
}

/** name: Feldname, damit feste Werte passend übersetzt werden */
function Value({ name = "", value }: { name?: string; value: unknown }) {
  if (value === null || value === undefined || value === "") {
    return <span className="muted">–</span>;
  }
  if (Array.isArray(value)) {
    if (value.length === 0) return <span className="muted">–</span>;
    if (value.every(isPlainObject)) return <ObjectTable rows={value as Plain[]} />;
    if (value.every((item) => !isPlainObject(item) && !Array.isArray(item))) {
      return <>{value.map((item) => fieldValue(name, item)).join(", ")}</>;
    }
    return (
      <ul className="nested-list">
        {value.map((item, index) => (
          <li key={index}>
            <Value value={item} />
          </li>
        ))}
      </ul>
    );
  }
  if (isPlainObject(value)) return <DefinitionList obj={value} />;
  return <>{fieldValue(name, value)}</>;
}

/** Objekte und Tabellen brauchen die volle Breite */
function isBlock(value: unknown): boolean {
  return (isPlainObject(value) && Object.keys(value).length > 0) || (Array.isArray(value) && value.some(isPlainObject));
}

function DefinitionList({ obj }: { obj: Plain }) {
  const entries = Object.entries(obj);
  if (entries.length === 0) return <span className="muted">–</span>;
  return (
    <dl className="def">
      {entries.map(([key, item]) => (
        <div className={`def-row${isBlock(item) ? " block" : ""}`} key={key}>
          <dt>{fieldLabel(key)}</dt>
          <dd>
            <Value name={key} value={item} />
          </dd>
        </div>
      ))}
    </dl>
  );
}

function ObjectTable({ rows }: { rows: Plain[] }) {
  const columns: string[] = [];
  for (const row of rows) {
    for (const key of Object.keys(row)) {
      if (!columns.includes(key)) columns.push(key);
    }
  }
  return (
    <div className="table-scroll nested-table">
      <table>
        <thead>
          <tr>
            {columns.map((column) => (
              <th key={column}>{fieldLabel(column)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((row, index) => (
            <tr key={index}>
              {columns.map((column) => (
                <td key={column}>
                  <Value name={column} value={row[column]} />
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
