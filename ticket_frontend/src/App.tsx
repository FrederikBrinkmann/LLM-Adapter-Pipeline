import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import type { CollectionInfo, RecordItem } from "./api";
import { CollectionList } from "./components/CollectionList";
import { RecordDetail } from "./components/RecordDetail";
import { RecordTable } from "./components/RecordTable";
import { collectionLabel, extraColumns } from "./format";

const POLL_MS = 4000;
const HIGHLIGHT_MS = 2500;
const TENANT_KEY = "demo-target-tenant";
const DEFAULT_TENANT = "demo";

function loadTenant(): string {
  try {
    return localStorage.getItem(TENANT_KEY) || DEFAULT_TENANT;
  } catch {
    return DEFAULT_TENANT;
  }
}

function App() {
  const [tenant, setTenant] = useState<string>(loadTenant);
  const [collections, setCollections] = useState<CollectionInfo[]>([]);
  const [selected, setSelected] = useState<string | null>(null);
  const [records, setRecords] = useState<{ key: string; items: RecordItem[] }>({ key: "", items: [] });
  const [selectedId, setSelectedId] = useState<number | null>(null);
  const [freshIds, setFreshIds] = useState<Set<number>>(() => new Set());
  const [online, setOnline] = useState(true);
  const [notice, setNotice] = useState<string | null>(null);
  const [reloadToken, setReloadToken] = useState(0);
  const maxSeen = useRef<{ key: string; max: number } | null>(null);
  const freshTimer = useRef<number | undefined>(undefined);

  // Mandant dauerhaft im Browser speichern.
  useEffect(() => {
    try {
      localStorage.setItem(TENANT_KEY, tenant);
    } catch {
      // Speicher nicht verfügbar: nicht kritisch.
    }
  }, [tenant]);

  // Sammlungen pollen.
  useEffect(() => {
    let cancelled = false;
    const load = async () => {
      try {
        const list = await api.collections(tenant);
        if (cancelled) return;
        setCollections(list);
        setOnline(true);
      } catch {
        if (!cancelled) setOnline(false);
      }
    };
    void load();
    const id = window.setInterval(load, POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [tenant, reloadToken]);

  useEffect(() => {
    return () => window.clearTimeout(freshTimer.current);
  }, []);

  const active = collections.some((c) => c.name === selected)
    ? selected
    : (collections[0]?.name ?? null);
  const key = `${tenant}|${active ?? ""}`;

  // Datensätze der aktiven Sammlung pollen und neu eingetroffene markieren.
  useEffect(() => {
    if (active === null) return;
    let cancelled = false;
    const load = async () => {
      try {
        const items = await api.records(tenant, active);
        if (cancelled) return;
        const previous = maxSeen.current;
        const sameScope = previous !== null && previous.key === key;
        const max = items.reduce((m, r) => Math.max(m, r.id), 0);

        if (sameScope) {
          const arrived = items.filter((r) => r.id > previous.max).map((r) => r.id);
          if (arrived.length > 0) {
            setFreshIds(new Set(arrived));
            window.clearTimeout(freshTimer.current);
            freshTimer.current = window.setTimeout(() => setFreshIds(new Set()), HIGHLIGHT_MS);
          }
        }
        maxSeen.current = { key, max: sameScope ? Math.max(max, previous.max) : max };
        setRecords({ key, items });
        setOnline(true);
      } catch {
        if (!cancelled) setOnline(false);
      }
    };
    void load();
    const id = window.setInterval(load, POLL_MS);
    return () => {
      cancelled = true;
      window.clearInterval(id);
    };
  }, [tenant, active, key, reloadToken]);

  const items = records.key === key ? records.items : [];
  const selectedRecord = items.find((r) => r.id === selectedId) ?? null;
  const extraKeys = extraColumns(items);

  const handleTenant = (value: string) => {
    setTenant(value);
    setSelected(null);
    setSelectedId(null);
    setFreshIds(new Set());
  };

  const handleSelectCollection = (name: string) => {
    setSelected(name);
    setSelectedId(null);
    setFreshIds(new Set());
  };

  const handleUpdated = (updated: RecordItem) => {
    setRecords((prev) => ({
      key: prev.key,
      items: prev.items.map((r) => (r.id === updated.id ? updated : r)),
    }));
  };

  const handleClear = async () => {
    if (!window.confirm("Alle Datensätze dieses Mandanten löschen? Das lässt sich nicht rückgängig machen.")) {
      return;
    }
    try {
      const result = await api.clearRecords(tenant);
      setNotice(`${result.deleted} Datensätze gelöscht.`);
      setSelected(null);
      setSelectedId(null);
      setReloadToken((n) => n + 1);
    } catch (err) {
      setNotice(err instanceof Error ? err.message : "Löschen fehlgeschlagen.");
    }
  };

  return (
    <div className="app">
      <header className="bar">
        <span className="brand">Demo-Zielsystem</span>
        <label className="tenant-field">
          Mandant
          <input
            type="text"
            value={tenant}
            spellCheck={false}
            autoComplete="off"
            onChange={(event) => handleTenant(event.target.value)}
          />
        </label>
        <div className={`live${online ? "" : " offline"}`} role="status">
          <span className="dot" aria-hidden="true" />
          {online ? "Verbunden" : "Keine Verbindung"}
        </div>
      </header>

      <div className="page">
      <div className="intro">
        <h1>So kommt es beim Kunden an</h1>
        <p>Neue Vorgänge aus Inbound Lab erscheinen hier von allein.</p>
      </div>

      {collections.length === 0 ? (
        <section className="card empty-state">
          <h2>Noch nichts angekommen</h2>
          <p className="muted">Schicke im Admin unter „Vorführen“ eine Beispielmail ins System.</p>
        </section>
      ) : (
        <div className={`layout${selectedRecord ? " with-detail" : ""}`}>
          <CollectionList
            collections={collections}
            active={active}
            onSelect={handleSelectCollection}
            onClear={handleClear}
          />

          <main className="card">
            <div className="table-head">
              <h2>{active && collectionLabel(active)}</h2>
              {notice && (
                <button type="button" className="notice" title="Ausblenden" onClick={() => setNotice(null)}>
                  {notice}
                </button>
              )}
            </div>
            {items.length === 0 ? (
              <p className="muted pad">Keine Datensätze in dieser Sammlung.</p>
            ) : (
              <RecordTable
                items={items}
                extraKeys={extraKeys}
                freshIds={freshIds}
                selectedId={selectedId}
                onSelect={setSelectedId}
              />
            )}
          </main>

          {selectedRecord && (
            <RecordDetail
              key={selectedRecord.id}
              record={selectedRecord}
              onUpdated={handleUpdated}
              onClose={() => setSelectedId(null)}
            />
          )}
        </div>
      )}
      </div>
    </div>
  );
}

export default App;
