import { useEffect, useRef, useState, type ReactNode } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { get, ROLE_LABEL } from "../api";
import { useAuth } from "../auth";
import { LegalFooter, ProtoHint } from "./Legal";
import { Popover } from "./motion";

/** Anzahl offener Prüfungen; lädt bei jedem Seitenwechsel und alle 30 s neu. */
function useOpenReviews(tenantId: number | undefined) {
  const location = useLocation();
  const [count, setCount] = useState(0);
  useEffect(() => {
    if (!tenantId) return;
    let alive = true;
    const load = () =>
      get<{ by_status: Record<string, number> }>("/jobs/overview")
        .then((o) => alive && setCount(o.by_status?.needs_review ?? 0))
        .catch(() => undefined);
    void load();
    const timer = window.setInterval(load, 30_000);
    window.addEventListener("jobs-changed", load);
    return () => { alive = false; window.clearInterval(timer); window.removeEventListener("jobs-changed", load); };
  }, [tenantId, location.pathname, location.search]);
  return count;
}

/** Mandantenwahl für alle, die mehr als einen Mandanten sehen. */
function TenantSwitch() {
  const { me, tenant, selectTenant } = useAuth();
  if (!me || me.tenants.length < 2) return null;
  return (
    <label className="field tenant-switch">
      Mandant
      <select value={tenant?.slug ?? ""} onChange={(e) => void selectTenant(e.target.value || null)}>
        {me.tenants.map((t) => (
          <option key={t.id} value={t.slug}>
            {t.name}{t.is_sandbox ? " (Sandbox)" : ""}
          </option>
        ))}
      </select>
    </label>
  );
}

export function Layout() {
  const { me, tenant, logout, can } = useAuth();
  const location = useLocation();
  const openReviews = useOpenReviews(tenant?.id);
  const [navOpen, setNavOpen] = useState(false);
  const main = useRef<HTMLElement>(null);
  const first = useRef(true);
  useEffect(() => {
    setNavOpen(false);
    // Nach einem Seitenwechsel beginnt die Tastatur- und Screenreader-Navigation im Inhalt
    if (first.current) { first.current = false; return; }
    main.current?.focus({ preventScroll: true });
  }, [location.pathname]);
  useEffect(() => {
    if (!navOpen) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setNavOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [navOpen]);
  if (!me) return null;
  const isAdmin = can("admin");
  const isSuperadmin = me.user.is_superadmin;
  const role = me.current_role ?? (isSuperadmin ? "superadmin" : null);
  const initials = (me.user.name || me.user.email).split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((s) => s[0]!.toUpperCase()).join("");

  return (
    <div className={`shell ${navOpen ? "nav-open" : ""}`}>
      <a className="skip-link" href="#inhalt">Zum Inhalt springen</a>
      <div className="topbar">
        <Link to="/" className="logo"><i aria-hidden="true" />Inbound Lab</Link>
        <button className="btn ghost small" onClick={() => setNavOpen((v) => !v)} aria-expanded={navOpen} aria-controls="seitenleiste">Menü</button>
      </div>
      {navOpen && <div className="nav-backdrop" aria-hidden="true" onClick={() => setNavOpen(false)} />}
      <aside className="side" id="seitenleiste">
        <Link to="/" className="logo"><i aria-hidden="true" />Inbound Lab</Link>
        {tenant && <Link to="/demo" className="demo-link"><b aria-hidden="true" />Vorführen</Link>}
        <TenantSwitch />
        <nav className="nav" aria-label="Hauptnavigation">
          <NavGroup title="Arbeiten">
            <NavLink to="/" end>Übersicht</NavLink>
            <NavLink to="/inbox" aria-label={openReviews > 0 ? `Posteingang, ${openReviews} zu prüfen` : undefined}>
              Posteingang
              {openReviews > 0 && <span className="count" aria-hidden="true">{openReviews}</span>}
            </NavLink>
            <NavLink to="/playground">Ausprobieren</NavLink>
          </NavGroup>
          {isAdmin && (
            <NavGroup title="Einrichten">
              <NavLink to="/usecases">Anwendungsfälle</NavLink>
              <NavLink to="/mailboxes">Postfächer</NavLink>
              <NavLink to="/connectors">Zielsysteme</NavLink>
            </NavGroup>
          )}
          {isAdmin && (
            <NavGroup title="Verwaltung">
              <NavLink to="/members">Mitglieder</NavLink>
              <NavLink to="/api-keys">API-Keys</NavLink>
              <NavLink to="/audit">Protokoll</NavLink>
              <NavLink to="/settings">Einstellungen</NavLink>
            </NavGroup>
          )}
          {isSuperadmin && (
            <NavGroup title="RAUM5">
              <NavLink to="/tenants">Mandanten</NavLink>
            </NavGroup>
          )}
        </nav>
        <div className="side-foot">
          <div className="account">
            <Popover
              label="Konto" placement="top-start" triggerClassName="account-trigger"
              triggerLabel={`Konto von ${me.user.name || me.user.email}`}
              trigger={<>
                <span className="avatar" aria-hidden>{initials}</span>
                <span className="who">
                  <b>{me.user.name || me.user.email}</b>
                  <span>{role ? ROLE_LABEL[role] : "ohne Rolle"}{tenant ? ` · ${tenant.name}` : ""}</span>
                </span>
                <span className="chev" aria-hidden>▾</span>
              </>}
            >
              {(close) => <>
                <NavLink role="menuitem" to="/konto" onClick={close}>Mein Konto</NavLink>
                <button role="menuitem" type="button" onClick={() => { close(); void logout(); }}>Abmelden</button>
              </>}
            </Popover>
          </div>
        </div>
      </aside>
      <main className="main" id="inhalt" ref={main} tabIndex={-1}>
        <div style={{ marginBottom: 16 }}><ProtoHint /></div>
        {!tenant && (
          <div className="alert warn" role="status" style={{ marginBottom: 16 }}>
            {isSuperadmin
              ? "Noch kein Mandant vorhanden. Lege unter „Mandanten“ einen an."
              : "Du gehörst noch zu keinem Mandanten. Über eine Einladung bekommst du Zugriff; dein Konto kannst du unter „Mein Konto“ löschen."}
          </div>
        )}
        <Outlet />
        <LegalFooter />
      </main>
    </div>
  );
}

/** Abschnitt der Navigation mit Überschrift, für Screenreader als Gruppe ausgezeichnet. */
function NavGroup({ title, children }: { title: string; children: ReactNode }) {
  const id = `nav-${title.toLowerCase()}`;
  return (
    <div role="group" aria-labelledby={id} className="nav-group">
      <div className="group" id={id}>{title}</div>
      {children}
    </div>
  );
}
