import { useEffect, useMemo, useState } from "react";
import { Link, useParams } from "react-router-dom";
import {
  formatDate, get, patch, post, put, PRIORITY_LABEL,
  type Category, type Connector, type FieldDef, type ModelInfo, type Priority, type UseCase, type UseCaseConfig, type UseCaseVersion,
} from "../api";
import { FieldTable, JsonInput, PRIORITIES, RuleEditor, toKey } from "../components/ConfigParts";
import { Alert, Json, Loading, Modal, PageHead, Tabs, useAction, useLoad } from "../components/ui";
import { PlaygroundPanel } from "./Playground";

type Tab = "general" | "common" | "categories" | "rules" | "mapping" | "json" | "test" | "versions";
const RESERVED = ["summary", "category", "priority", "confidence", "items", "keys", "values", "get", "pop", "update", "copy", "clear", "setdefault", "popitem"];

function exampleValue(f: FieldDef): unknown {
  if (f.example) return f.example;
  switch (f.type) {
    case "number": case "integer": return 1200;
    case "boolean": return true;
    case "date": return "2026-12-14";
    case "enum": return f.enum_values?.[0] ?? null;
    case "email": return "kunde@example.org";
    case "phone": return "0431 123456";
    case "list": return [Object.fromEntries((f.item_fields ?? []).map((i) => [i.name, i.type === "number" || i.type === "integer" ? 2 : i.enum_values?.[0] ?? i.name]))];
    default: return f.label || f.name;
  }
}

function sampleContext(config: UseCaseConfig, cat: Category | undefined, uc: UseCase) {
  const fields = [...(config.common_fields ?? []), ...(cat?.fields ?? [])];
  return {
    summary: "Beispiel: kurze Zusammenfassung der Mail",
    category: cat?.key ?? "", category_label: cat?.label ?? "", priority: cat?.default_priority ?? "medium", confidence: 0.93,
    fields: Object.fromEntries(fields.map((f) => [f.name, exampleValue(f)])),
    field_confidence: {}, missing_fields: [],
    job: { id: 123, source: "imap" }, use_case: { id: uc.id, slug: uc.slug, name: uc.name },
    email: { subject: "Beispielbetreff", sender_email: "kunde@example.org", sender_name: "Erika Muster", message_id: "<abc@example.org>", received_at: null, text: "…" },
  };
}

function MappingPreview({ mapping, context }: { mapping: unknown; context: Record<string, unknown> }) {
  const [out, setOut] = useState<{ ok: boolean; payload?: unknown; error?: string } | null>(null);
  const key = JSON.stringify([mapping, context]);
  useEffect(() => {
    if (!mapping) { setOut(null); return; }
    const t = setTimeout(() => {
      post<{ ok: boolean; payload?: unknown; error?: string }>("/usecases/render-mapping", { mapping, context })
        .then(setOut).catch((e) => setOut({ ok: false, error: String(e.message ?? e) }));
    }, 350);
    return () => clearTimeout(t);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key]);
  if (!mapping) return <p className="small muted">Ohne Mapping geht ein Standard-Payload raus (Kategorie, Priorität, Zusammenfassung, alle Felder).</p>;
  if (!out) return <Loading label="Rendere …" />;
  return out.ok ? <Json value={out.payload} /> : <Alert>{out.error}</Alert>;
}

export default function UseCaseEditor() {
  const { id } = useParams();
  const { data: uc, setData: setUc, error: loadError } = useLoad(() => get<UseCase>(`/usecases/${id}`), [id]);
  const { data: connectors } = useLoad(() => get<Connector[]>("/connectors"), []);
  const { data: models } = useLoad(() => get<ModelInfo[]>("/models"), []);
  const { data: versions, reload: reloadVersions } = useLoad(() => get<UseCaseVersion[]>(`/usecases/${id}/versions`), [id]);
  const [config, setConfig] = useState<UseCaseConfig | null>(null);
  const [meta, setMeta] = useState({ name: "", description: "", active: true });
  const [tab, setTab] = useState<Tab>("categories");
  const [catIndex, setCatIndex] = useState(0);
  const [note, setNote] = useState("");
  const [saved, setSaved] = useState<string | null>(null);
  const [viewVersion, setViewVersion] = useState<UseCaseVersion | null>(null);
  const action = useAction();

  useEffect(() => {
    if (uc) {
      setConfig(uc.config ?? null);
      setMeta({ name: uc.name, description: uc.description, active: uc.active });
    }
  }, [uc]);

  const original = useMemo(() => JSON.stringify(uc?.config ?? null), [uc]);
  const dirty = !!config && JSON.stringify(config) !== original;
  const metaDirty = !!uc && (meta.name !== uc.name || meta.description !== uc.description || meta.active !== uc.active);

  useEffect(() => {
    const warn = (e: BeforeUnloadEvent) => { if (dirty) e.preventDefault(); };
    window.addEventListener("beforeunload", warn);
    return () => window.removeEventListener("beforeunload", warn);
  }, [dirty]);

  if (loadError) return <Alert>{loadError}</Alert>;
  if (!uc || !config) return <Loading />;

  const set = (patchCfg: Partial<UseCaseConfig>) => { setConfig({ ...config, ...patchCfg }); setSaved(null); };
  const cats = config.categories;
  const cat = cats[Math.min(catIndex, cats.length - 1)];
  const setCat = (patchCat: Partial<Category>) => set({ categories: cats.map((c, i) => (c === cat ? { ...c, ...patchCat } : c)) });
  const common = config.common_fields ?? [];
  const allFieldNames = [...new Set([...common, ...cats.flatMap((c) => c.fields ?? [])].map((f) => f.name))];

  const addCategory = () => {
    const n = cats.length + 1;
    set({ categories: [...cats, { key: `kategorie_${n}`, label: `Kategorie ${n}`, description: "", fields: [], connector_ids: cat?.connector_ids ?? [] }] });
    setCatIndex(cats.length);
  };
  const removeCategory = () => {
    if (cats.length <= 1 || !window.confirm(`Kategorie „${cat.label}“ entfernen?`)) return;
    set({
      categories: cats.filter((c) => c !== cat),
      fallback_category: config.fallback_category === cat.key ? null : config.fallback_category,
    });
    setCatIndex(0);
  };

  const validate = async () => {
    const res = await action.run(() => post<{ ok: boolean }>("/usecases/validate", { config }));
    if (res) setSaved("Konfiguration ist gültig.");
  };
  const save = async () => {
    if (metaDirty) {
      const m = await action.run(() => patch<UseCase>(`/usecases/${uc.id}`, meta));
      if (!m) return;
    }
    if (dirty) {
      const res = await action.run(() => put<UseCase>(`/usecases/${uc.id}/config`, { config, note }));
      if (!res) return;
      setUc({ ...res, config: res.config ?? config });
      setNote("");
      void reloadVersions();
      setSaved(`Gespeichert als Version ${res.current_version}.`);
    } else {
      const fresh = await get<UseCase>(`/usecases/${uc.id}`);
      setUc(fresh);
      setSaved("Gespeichert.");
    }
  };
  const loadVersion = async (v: number) => {
    const res = await action.run(() => get<UseCaseVersion>(`/usecases/${uc.id}/versions/${v}`));
    if (res) setViewVersion(res);
  };

  const threshold = (value: number | null | undefined) => (value === null || value === undefined ? "" : Math.round(value * 100));

  return (
    <>
      <PageHead title={meta.name || uc.name} sub={<span className="row"><Link to="/usecases">← Use-Cases</Link><span className="mono">{uc.slug}</span><span>Version {uc.current_version}</span></span>}>
        <Link className="btn ghost" to={`/playground?usecase=${uc.id}`}>Im Playground öffnen</Link>
      </PageHead>

      <div className="toolbar row between">
        <div className="row">
          {dirty ? <span className="badge warn">Ungespeicherte Änderungen</span> : <span className="badge ok">Gespeichert</span>}
          {saved && <span className="small muted">{saved}</span>}
        </div>
        <div className="row">
          <input className="inline" style={{ width: 260 }} placeholder="Notiz zur Änderung (optional)" value={note} onChange={(e) => setNote(e.target.value)} />
          <button className="btn ghost" onClick={() => void validate()} disabled={action.busy}>Prüfen</button>
          {dirty && <button className="btn ghost" onClick={() => { setConfig(uc.config ?? null); setSaved(null); }}>Verwerfen</button>}
          <button className="btn" onClick={() => void save()} disabled={action.busy || (!dirty && !metaDirty)}>Speichern</button>
        </div>
      </div>
      <Alert>{action.error}</Alert>

      <Tabs<Tab> value={tab} onChange={setTab} items={[
        { key: "general", label: "Allgemein" },
        { key: "common", label: `Gemeinsame Felder (${common.length})` },
        { key: "categories", label: `Kategorien (${cats.length})` },
        { key: "rules", label: "Priorität" },
        { key: "mapping", label: "Mapping" },
        { key: "test", label: "Testen" },
        { key: "json", label: "JSON" },
        { key: "versions", label: "Versionen" },
      ]} />

      {tab === "general" && (
        <div className="grid2">
          <div className="card stack">
            <h2>Use-Case</h2>
            <label className="field">Name<input value={meta.name} onChange={(e) => setMeta({ ...meta, name: e.target.value })} /></label>
            <label className="field">Beschreibung<input value={meta.description} onChange={(e) => setMeta({ ...meta, description: e.target.value })} /></label>
            <label className="check"><input type="checkbox" checked={meta.active} onChange={(e) => setMeta({ ...meta, active: e.target.checked })} /> Aktiv (nimmt neue Mails an)</label>
          </div>
          <div className="card stack">
            <h2>Modell und Schwelle</h2>
            <label className="field">Sprachmodell
              <select value={config.default_model ?? ""} onChange={(e) => set({ default_model: e.target.value || null })}>
                <option value="">Standard des Servers</option>
                {models?.map((m) => <option key={m.model_id} value={m.model_id}>{m.display_name}{m.experimental ? " (experimentell)" : ""}</option>)}
              </select>
            </label>
            <label className="field">Prüfschwelle in %
              <input type="number" min={0} max={100} value={threshold(config.review_threshold)} onChange={(e) => set({ review_threshold: Number(e.target.value) / 100 })} />
              <span className="hint">Liegt die Sicherheit darunter, geht der Vorgang in die Prüfung. Pro Kategorie überschreibbar.</span>
            </label>
            <label className="field">Kategorie, wenn nichts passt
              <select value={config.fallback_category ?? ""} onChange={(e) => set({ fallback_category: e.target.value || null })}>
                <option value="">keine (Fehler)</option>
                {cats.map((c) => <option key={c.key} value={c.key}>{c.label}</option>)}
              </select>
            </label>
          </div>
          <div className="card stack">
            <h2>Kontext für das Modell</h2>
            <label className="field">Branche / Geschäft<input value={config.domain ?? ""} onChange={(e) => set({ domain: e.target.value })} placeholder="z. B. Sachversicherung, Schadenbearbeitung" /></label>
            <label className="field">Hinweise<textarea rows={4} value={config.prompt_hints ?? ""} onChange={(e) => set({ prompt_hints: e.target.value })} placeholder="z. B. Kundennummern haben das Format K-12345." /></label>
            <label className="field">Sprache<input value={config.language ?? "de"} onChange={(e) => set({ language: e.target.value })} /></label>
          </div>
          <div className="card stack">
            <h2>Nachfragen</h2>
            <label className="field">Absendername<input value={config.sender_name ?? ""} onChange={(e) => set({ sender_name: e.target.value })} placeholder="leer = Einstellung des Mandanten" /></label>
            <label className="field">Signatur<textarea rows={3} value={config.signature ?? ""} onChange={(e) => set({ signature: e.target.value })} placeholder="leer = Einstellung des Mandanten" /></label>
          </div>
        </div>
      )}

      {tab === "common" && (
        <div className="card stack">
          <p className="muted small">Diese Felder werden in jeder Kategorie ausgelesen, z. B. Name, Kundennummer oder Vertragsnummer.</p>
          <FieldTable fields={common} onChange={(f) => set({ common_fields: f })} reserved={RESERVED} />
        </div>
      )}

      {tab === "categories" && cat && (
        <div className="editor">
          <div className="card stack" style={{ padding: 10 }}>
            <div className="cat-list">
              {cats.map((c, i) => (
                <button key={i} className={c === cat ? "active" : ""} onClick={() => setCatIndex(i)}>
                  <span>{c.label || c.key}</span><span className="faint small">{(c.fields ?? []).length}</span>
                </button>
              ))}
            </div>
            <button className="btn ghost small" onClick={addCategory}>+ Kategorie</button>
          </div>
          <div className="stack">
            <div className="card stack">
              <div className="row between"><h2>{cat.label || cat.key}</h2><button className="btn danger small" onClick={removeCategory} disabled={cats.length <= 1}>Kategorie entfernen</button></div>
              <div className="grid2">
                <label className="field">Bezeichnung<input value={cat.label} onChange={(e) => {
                  const label = e.target.value;
                  const auto = toKey(cat.label) === cat.key || /^kategorie_\d+$/.test(cat.key);
                  const key = auto ? toKey(label) || cat.key : cat.key;
                  setCat({ label, key });
                  if (auto && config.fallback_category === cat.key) set({ fallback_category: key });
                }} /></label>
                <label className="field">Schlüssel<input className="mono" value={cat.key} onChange={(e) => setCat({ key: e.target.value })} /></label>
              </div>
              <label className="field">Woran erkennt man sie? <span className="hint">Beschreibung für die Klassifikation</span>
                <input value={cat.description ?? ""} onChange={(e) => setCat({ description: e.target.value })} />
              </label>
              <label className="field">Typische Wörter (mit Komma)
                <input defaultValue={(cat.keywords ?? []).join(", ")} key={`kw-${cat.key}`} onBlur={(e) => setCat({ keywords: e.target.value.split(",").map((s) => s.trim()).filter(Boolean) })} />
              </label>
            </div>
            <div className="card stack">
              <h3>Felder dieser Kategorie</h3>
              <FieldTable fields={cat.fields ?? []} onChange={(f) => setCat({ fields: f })} reserved={[...RESERVED, ...common.map((c) => c.name)]} />
            </div>
            <div className="grid2">
              <div className="card stack">
                <h3>Zielsysteme</h3>
                {connectors?.length ? connectors.map((c) => (
                  <label key={c.id} className="check">
                    <input type="checkbox" checked={(cat.connector_ids ?? []).includes(c.id)} onChange={(e) => setCat({
                      connector_ids: e.target.checked ? [...(cat.connector_ids ?? []), c.id] : (cat.connector_ids ?? []).filter((x) => x !== c.id),
                    })} />
                    {c.name} <span className="badge">{c.type}</span>
                  </label>
                )) : <p className="small muted">Noch kein Zielsystem. <Link to="/connectors">Anlegen</Link></p>}
                {(cat.connector_ids ?? []).length === 0 && <span className="small" style={{ color: "var(--co)" }}>Ohne Zielsystem landet jeder Vorgang in der Prüfung.</span>}
              </div>
              <div className="card stack">
                <h3>Ablauf</h3>
                <label className="field">Standard-Priorität
                  <select value={cat.default_priority ?? "medium"} onChange={(e) => setCat({ default_priority: e.target.value as Priority })}>
                    {PRIORITIES.map((p) => <option key={p} value={p}>{PRIORITY_LABEL[p]}</option>)}
                  </select>
                </label>
                <label className="field">Eigene Prüfschwelle in %
                  <input type="number" min={0} max={100} placeholder={`Standard ${threshold(config.review_threshold)}`} value={threshold(cat.review_threshold)}
                    onChange={(e) => setCat({ review_threshold: e.target.value === "" ? null : Number(e.target.value) / 100 })} />
                </label>
                <label className="check"><input type="checkbox" checked={cat.auto_deliver !== false} onChange={(e) => setCat({ auto_deliver: e.target.checked })} /> Sichere Vorgänge automatisch zustellen</label>
                <label className="check"><input type="checkbox" checked={!!cat.always_review} onChange={(e) => setCat({ always_review: e.target.checked })} /> Immer von einem Menschen prüfen lassen</label>
              </div>
            </div>
            <div className="card stack">
              <h3>Prioritätsregeln dieser Kategorie</h3>
              <RuleEditor rules={cat.priority_rules ?? []} onChange={(r) => setCat({ priority_rules: r })} fieldNames={[...common, ...(cat.fields ?? [])].map((f) => f.name)} />
            </div>
            <div className="card stack">
              <div className="row between">
                <h3>Eigenes Mapping für diese Kategorie</h3>
                <label className="check small"><input type="checkbox" checked={!!cat.mapping} onChange={(e) => setCat({ mapping: e.target.checked ? config.default_mapping ?? { title: "{{ summary }}" } : null })} /> eigenes Mapping</label>
              </div>
              {cat.mapping ? (
                <div className="grid2">
                  <JsonInput key={`map-${cat.key}`} value={cat.mapping} onChange={(m) => setCat({ mapping: m })} />
                  <MappingPreview mapping={cat.mapping} context={sampleContext(config, cat, uc)} />
                </div>
              ) : <p className="small muted">Nutzt das Mapping des Use-Cases (Reiter „Mapping“).</p>}
            </div>
            <div className="card stack">
              <h3>Hinweise für Nachfragen</h3>
              <textarea rows={3} value={cat.followup_instructions ?? ""} onChange={(e) => setCat({ followup_instructions: e.target.value })} placeholder="z. B. Bei fehlender Police freundlich nach der Versicherungsscheinnummer fragen." />
            </div>
          </div>
        </div>
      )}

      {tab === "rules" && (
        <div className="card stack">
          <p className="muted small">Regeln für alle Kategorien. Sie werden nach den Regeln der Kategorie geprüft. Die erste zutreffende Regel gewinnt, sonst gilt die Standard-Priorität der Kategorie.</p>
          <RuleEditor rules={config.priority_rules ?? []} onChange={(r) => set({ priority_rules: r })} fieldNames={allFieldNames} />
        </div>
      )}

      {tab === "mapping" && (
        <div className="split">
          <div className="card stack">
            <h2>Mapping ins Zielsystem</h2>
            <p className="small muted">JSON-Vorlage mit Platzhaltern. <code>{"{{ fields.name }}"}</code> setzt ein Feld ein, <code>{"{{ summary }}"}</code>, <code>{"{{ category }}"}</code>, <code>{"{{ priority }}"}</code>, <code>{"{{ email.sender_email }}"}</code> und <code>{"{{ job.id }}"}</code> stehen auch zur Verfügung. Ein Platzhalter allein behält den Typ (Zahl, Liste).</p>
            <JsonInput value={config.default_mapping ?? null} onChange={(m) => set({ default_mapping: m })} rows={22} allowNull />
          </div>
          <div className="card stack">
            <div className="row between">
              <h2>Vorschau</h2>
              <select className="inline" style={{ width: "auto" }} value={catIndex} onChange={(e) => setCatIndex(Number(e.target.value))}>
                {cats.map((c, i) => <option key={i} value={i}>{c.label}</option>)}
              </select>
            </div>
            <p className="small faint">Mit Beispielwerten aus den Felddefinitionen.</p>
            <MappingPreview mapping={config.default_mapping} context={sampleContext(config, cat, uc)} />
          </div>
        </div>
      )}

      {tab === "test" && (
        <>
          {dirty && <Alert kind="info">Getestet wird der aktuelle Stand im Editor, auch wenn er noch nicht gespeichert ist.</Alert>}
          <div style={{ marginTop: 12 }}><PlaygroundPanel useCaseId={uc.id} config={config} embedded /></div>
        </>
      )}

      {tab === "json" && (
        <div className="card stack">
          <p className="small muted">Die ganze Konfiguration. Für Sonderwünsche, die das Formular nicht abdeckt. „Prüfen“ zeigt Fehler, bevor gespeichert wird.</p>
          <JsonInput value={config} onChange={(c) => { if (c && typeof c === "object") setConfig(c); }} rows={32} />
        </div>
      )}

      {tab === "versions" && (
        <div className="card flat">
          <table>
            <thead><tr><th>Version</th><th>Notiz</th><th>Gespeichert</th><th /></tr></thead>
            <tbody>
              {versions?.map((v) => (
                <tr key={v.id}>
                  <td>v{v.version} {v.version === uc.current_version && <span className="badge ok">aktuell</span>}</td>
                  <td>{v.note || <span className="faint">–</span>}</td>
                  <td className="small">{formatDate(v.created_at)}</td>
                  <td style={{ textAlign: "right" }}><button className="btn ghost small" onClick={() => void loadVersion(v.version)}>Ansehen</button></td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="small faint" style={{ padding: 12 }}>Jeder Vorgang merkt sich, mit welcher Version er verarbeitet wurde.</p>
        </div>
      )}

      {viewVersion && (
        <Modal title={`Version ${viewVersion.version}`} onClose={() => setViewVersion(null)} wide>
          <Json value={viewVersion.config} />
          <div className="row end">
            <button className="btn" onClick={() => {
              if (viewVersion.config) { setConfig(viewVersion.config); setSaved(`Version ${viewVersion.version} geladen – zum Übernehmen speichern.`); }
              setViewVersion(null);
              setTab("general");
            }}>In den Editor laden</button>
          </div>
        </Modal>
      )}
    </>
  );
}
