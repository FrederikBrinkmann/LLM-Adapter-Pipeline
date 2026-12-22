// Vergleich zweier Versionen eines Anwendungsfalls.
import { useMemo, useState } from "react";
import { formatDate, get, type UseCaseConfig, type UseCaseVersion } from "../api";
import { diffLines, stableJson, withContext } from "../diff";
import { Alert, Loading, useLoad } from "./ui";

export function VersionDiff({ useCaseId, versions, initial, current, onRestore }: {
  useCaseId: number;
  versions: UseCaseVersion[];
  /** [ältere, neuere] Version */
  initial: [number, number];
  current: number;
  onRestore: (version: number, config: UseCaseConfig) => void;
}) {
  const [from, setFrom] = useState(initial[0]);
  const [to, setTo] = useState(initial[1]);
  const { data, error } = useLoad(async () => {
    const [a, b] = await Promise.all([
      get<UseCaseVersion>(`/usecases/${useCaseId}/versions/${from}`),
      get<UseCaseVersion>(`/usecases/${useCaseId}/versions/${to}`),
    ]);
    return { a, b };
  }, [useCaseId, from, to]);

  const lines = useMemo(() => (data ? diffLines(stableJson(data.a.config), stableJson(data.b.config)) : null), [data]);
  const added = lines?.filter((l) => l.kind === "add").length ?? 0;
  const removed = lines?.filter((l) => l.kind === "del").length ?? 0;
  const shown = lines ? withContext(lines) : null;
  const label = (v: UseCaseVersion) => `Version ${v.version}${v.version === current ? " (aktuell)" : ""} · ${formatDate(v.created_at)}`;

  return (
    <div className="stack">
      <div className="row">
        <label className="field">Vorher
          <select value={from} onChange={(e) => setFrom(Number(e.target.value))}>
            {versions.map((v) => <option key={v.id} value={v.version}>{label(v)}</option>)}
          </select>
        </label>
        <label className="field">Nachher
          <select value={to} onChange={(e) => setTo(Number(e.target.value))}>
            {versions.map((v) => <option key={v.id} value={v.version}>{label(v)}</option>)}
          </select>
        </label>
      </div>
      <Alert>{error}</Alert>
      {!data || !shown ? !error && <Loading /> : (
        <>
          <p className="small" role="status">
            {added === 0 && removed === 0 ? "Keine Unterschiede." : `${added} ${added === 1 ? "Zeile" : "Zeilen"} hinzugefügt, ${removed} entfernt.`}
            {data.b.note && <> Notiz zu Version {to}: „{data.b.note}“</>}
          </p>
          {shown.length > 0 && (
            <pre className="diff" aria-label={`Unterschiede zwischen Version ${from} und ${to}`}>
              {shown.map((line, i) => line === null
                ? <span key={i} className="gap">⋯</span>
                : <span key={i} className={line.kind}><span className="mark" aria-hidden="true">{line.kind === "add" ? "+" : line.kind === "del" ? "−" : " "}</span>{line.kind !== "same" && <span className="sr-only">{line.kind === "add" ? "hinzugefügt: " : "entfernt: "}</span>}{line.text}{"\n"}</span>)}
            </pre>
          )}
          {to !== current && data.b.config && (
            <div className="row end">
              <button className="btn ghost" onClick={() => onRestore(to, data.b.config!)}>Version {to} in den Editor laden</button>
            </div>
          )}
        </>
      )}
    </div>
  );
}
