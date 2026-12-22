import { useEffect, useRef, useState } from "react";
import { api, APP_BASE, HttpError } from "./api";
import type { CollectionInfo, Me, RecordItem } from "./api";
import { CollectionList } from "./components/CollectionList";
import { RecordDetail } from "./components/RecordDetail";
import { RecordTable } from "./components/RecordTable";
import { collectionLabel, extraColumns } from "./format";

const POLL_MS = 4000;
const HIGHLIGHT_MS = 2500;
const TENANT_KEY = "demo-target-tenant";
// Mandantenwahl des Admins (gleicher Ursprung) als Vorschlag
const ADMIN_TENANT_KEY = "ilab.tenant";

function stored(key: string): string | null {
  try {
    return localStorage.getItem(key);
  } catch {
    return null;
  }
}

type Access = "loading" | "ok" | "login" | "terms" | "none";

function App() {
  const [me, setMe] = useState<Me | null>(null);
  const [access, setAccess] = useState<Access>("loading");
  const [tenant, setTenant] = useState<string>("");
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

  // Wer bin ich, welche Mandanten darf ich sehen?
  useEffect(() => {
    api
      .me()
      .then((data) => {
        setMe(data);
        if (data.terms.required) return setAccess("terms");
        if (data.tenants.length === 0) return setAccess("none");
        const allowed = new Set(data.tenants.map((t) => t.slug));
        const preferred = [stored(TENANT_KEY), stored(ADMIN_TENANT_KEY), data.current_tenant?.slug, data.tenants[0].slug];
        setTenant(preferred.find((slug): slug is string => !!slug && allowed.has(slug)) ?? data.tenants[0].slug);
        setAccess("ok");
      })
      .catch((err) => setAccess(err instanceof HttpError && err.status === 401 ? "login" : "none"));
  }, []);

  // Mandant dauerhaft im Browser speichern.
  useEffect(() => {
    if (!tenant) return;
    try {
      localStorage.setItem(TENANT_KEY, tenant);
    } catch {
      // Speicher nicht verfügbar: nicht kritisch.
    }
  }, [tenant]);

  // Sammlungen pollen.
  useEffect(() => {
    if (!tenant) return;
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
    if (active === null || !tenant) return;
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
  const activeCount = collections.find((c) => c.name === active)?.count ?? 0;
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
        {me && me.tenants.length > 0 && (
          <label className="tenant-field">
            Mandant
            <select value={tenant} onChange={(event) => handleTenant(event.target.value)}>
              {me.tenants.map((t) => (
                <option key={t.id} value={t.slug}>
                  {t.name}
                  {t.is_sandbox ? " (Sandbox)" : ""}
                </option>
              ))}
            </select>
          </label>
        )}
        {access === "ok" && (
          <div className={`live${online ? "" : " offline"}`} role="status">
            <span className="dot" aria-hidden="true" />
            {online ? "Verbunden" : "Keine Verbindung"}
          </div>
        )}
      </header>

      <div className="page">
      <div className="intro">
        <h1>So kommt es beim Kunden an</h1>
        <p>Neue Vorgänge aus Inbound Lab erscheinen hier von allein.</p>
      </div>

      <p className="proto-hint">Prototyp – bitte keine echten personenbezogenen Daten eingeben.</p>

      {access !== "ok" ? (
        <section className="card empty-state">
          {access === "loading" && <p className="muted">Lädt …</p>}
          {access === "login" && (
            <>
              <h2>Bitte anmelden</h2>
              <p className="muted">
                Das Zielsystem zeigt die Datensätze deiner Mandanten. <a href={APP_BASE}>Im Admin anmelden</a> und
                diese Seite danach neu laden.
              </p>
            </>
          )}
          {access === "terms" && (
            <>
              <h2>Nutzungsbedingungen fehlen</h2>
              <p className="muted">
                Bitte stimme zuerst <a href={APP_BASE}>im Admin</a> den Nutzungsbedingungen zu.
              </p>
            </>
          )}
          {access === "none" && (
            <>
              <h2>Kein Mandant</h2>
              <p className="muted">Du gehörst zu keinem Mandanten, dessen Datensätze du sehen darfst.</p>
            </>
          )}
        </section>
      ) : collections.length === 0 ? (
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
              {activeCount > items.length && (
                <span className="muted count-hint">neueste {items.length} von {activeCount}</span>
              )}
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
      <footer className="legal-foot">
        <span className="grow">Inbound Lab · Demo-Zielsystem</span>
        <a href={`${APP_BASE}datenschutz`}>Datenschutzhinweise</a>
        <a href={`${APP_BASE}agb`}>Nutzungsbedingungen</a>
        <a href="https://raum5.tech/impressum" rel="noopener">Impressum</a>
        <a href="https://raum5.tech/datenschutz" rel="noopener">Datenschutz raum5.tech</a>
      </footer>
      </div>
    </div>
  );
}

export default App;
