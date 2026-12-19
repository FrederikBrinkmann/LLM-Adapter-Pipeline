import { NavLink, Outlet } from "react-router-dom";
import { get, ROLE_LABEL } from "../api";
import { useAuth } from "../auth";
import { useLoad } from "./ui";

export function Layout() {
  const { me, tenant, logout, selectTenant, can } = useAuth();
  const { data: overview } = useLoad(
    () => (tenant ? get<{ by_status: Record<string, number> }>("/jobs/overview") : Promise.resolve(null)),
    [tenant?.id],
  );
  const openReviews = overview?.by_status?.needs_review ?? 0;
  if (!me) return null;

  return (
    <div className="shell">
      <aside className="side">
        <NavLink to="/" className="logo"><i />Inbound Lab</NavLink>
        {me.user.role === "superadmin" && (
          <label className="field" style={{ padding: "0 6px" }}>
            Mandant
            <select value={tenant?.slug ?? ""} onChange={(e) => void selectTenant(e.target.value || null)}>
              {me.tenants.map((t) => <option key={t.id} value={t.slug}>{t.name}</option>)}
            </select>
          </label>
        )}
        <nav className="nav">
          <NavLink to="/" end>Übersicht</NavLink>
          <div className="group">Arbeit</div>
          <NavLink to="/review">Prüfung {openReviews > 0 && <span className="count">{openReviews}</span>}</NavLink>
          <NavLink to="/jobs">Vorgänge</NavLink>
          <NavLink to="/playground">Playground</NavLink>
          {can("admin") && (
            <>
              <div className="group">Einrichtung</div>
              <NavLink to="/usecases">Use-Cases</NavLink>
              <NavLink to="/connectors">Zielsysteme</NavLink>
              <NavLink to="/mailboxes">Postfächer</NavLink>
              <div className="group">Verwaltung</div>
              <NavLink to="/users">Benutzer</NavLink>
              <NavLink to="/api-keys">API-Keys</NavLink>
              <NavLink to="/audit">Protokoll</NavLink>
              <NavLink to="/settings">Einstellungen</NavLink>
            </>
          )}
          {me.user.role === "superadmin" && <NavLink to="/tenants">Mandanten</NavLink>}
        </nav>
        <div className="side-foot">
          <div>
            <b style={{ color: "var(--ink)" }}>{me.user.name || me.user.email}</b>
            <div className="small">{ROLE_LABEL[me.user.role]}{tenant ? ` · ${tenant.name}` : ""}</div>
          </div>
          <button className="btn ghost small" onClick={logout}>Abmelden</button>
        </div>
      </aside>
      <main className="main">
        {!tenant && <div className="alert warn" style={{ marginBottom: 16 }}>Noch kein Mandant vorhanden. Lege unter „Mandanten“ einen an.</div>}
        <Outlet />
      </main>
    </div>
  );
}
