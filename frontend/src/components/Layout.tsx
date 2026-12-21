import { useEffect, useState } from "react";
import { Link, NavLink, Outlet, useLocation } from "react-router-dom";
import { get, ROLE_LABEL } from "../api";
import { useAuth } from "../auth";
import { LegalFooter, ProtoHint } from "./Legal";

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
  useEffect(() => setNavOpen(false), [location.pathname]);
  if (!me) return null;
  const isAdmin = can("admin");
  const isSuperadmin = me.user.is_superadmin;
  const role = me.current_role ?? (isSuperadmin ? "superadmin" : null);
  const initials = (me.user.name || me.user.email).split(/[\s@.]+/).filter(Boolean).slice(0, 2).map((s) => s[0]!.toUpperCase()).join("");

  return (
    <div className={`shell ${navOpen ? "nav-open" : ""}`}>
      <div className="topbar">
        <Link to="/" className="logo"><i />Inbound Lab</Link>
        <button className="btn ghost small" onClick={() => setNavOpen((v) => !v)} aria-expanded={navOpen}>Menü</button>
      </div>
      <aside className="side">
        <Link to="/" className="logo"><i />Inbound Lab</Link>
        {tenant && <Link to="/demo" className="demo-link"><b />Vorführen</Link>}
        <TenantSwitch />
        <nav className="nav" aria-label="Hauptnavigation">
          <div className="group">Arbeiten</div>
          <NavLink to="/" end>Übersicht</NavLink>
          <NavLink to="/inbox">Posteingang {openReviews > 0 && <span className="count" title="Zur Prüfung">{openReviews}</span>}</NavLink>
          <NavLink to="/playground">Playground</NavLink>
          {isAdmin && (
            <>
              <div className="group">Einrichten</div>
              <NavLink to="/usecases">Use-Cases</NavLink>
              <NavLink to="/connectors">Zielsysteme</NavLink>
              <NavLink to="/mailboxes">Postfächer</NavLink>
              <NavLink to="/members">Mitglieder</NavLink>
            </>
          )}
        </nav>
        <div className="side-foot">
          <details className="account">
            <summary>
              <span className="avatar" aria-hidden>{initials}</span>
              <span className="who">
                <b>{me.user.name || me.user.email}</b>
                <span>{role ? ROLE_LABEL[role] : "ohne Rolle"}{tenant ? ` · ${tenant.name}` : ""}</span>
              </span>
              <span className="chev" aria-hidden>▾</span>
            </summary>
            <div className="menu">
              {isAdmin && (
                <>
                  <NavLink to="/api-keys">API-Keys</NavLink>
                  <NavLink to="/audit">Protokoll</NavLink>
                  <NavLink to="/settings">Einstellungen</NavLink>
                </>
              )}
              {isSuperadmin && <NavLink to="/tenants">Mandanten</NavLink>}
              <NavLink to="/konto">Mein Konto</NavLink>
              <button onClick={() => void logout()}>Abmelden</button>
            </div>
          </details>
        </div>
      </aside>
      <main className="main">
        <div style={{ marginBottom: 16 }}><ProtoHint /></div>
        {!tenant && (
          <div className="alert warn" style={{ marginBottom: 16 }}>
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
