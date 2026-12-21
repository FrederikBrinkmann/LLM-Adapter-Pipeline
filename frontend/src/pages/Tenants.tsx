import { useState, type FormEvent } from "react";
import { del, formatDate, get, patch, post, type Tenant } from "../api";
import { useAuth } from "../auth";
import { Alert, Empty, Loading, Modal, PageHead, useAction, useLoad } from "../components/ui";
import { InviteLinkModal } from "./Members";

const MIN_PASSWORD = 10;
const UMLAUTS: Record<string, string> = { ä: "ae", ö: "oe", ü: "ue", ß: "ss" };

/** Kürzel aus dem Namen: Kleinbuchstaben, Umlaute ausgeschrieben, sonst Bindestrich. */
function slugify(value: string): string {
  return value
    .toLowerCase()
    .replace(/[äöüß]/g, (c) => UMLAUTS[c])
    .replace(/[^a-z0-9]+/g, "-")
    .replace(/^-+/, "")
    .slice(0, 41)
    .replace(/-+$/, "");
}

export default function Tenants() {
  const { me } = useAuth();
  if (!me?.user.is_superadmin) {
    return (
      <>
        <PageHead title="Mandanten" />
        <Alert>Nur für Superadmins.</Alert>
      </>
    );
  }
  return <TenantList />;
}

function TenantList() {
  const { tenant, selectTenant, reload: reloadAuth } = useAuth();
  const { data: tenants, error, loading, reload } = useLoad(() => get<Tenant[]>("/tenants"), []);
  const { error: actionError, busy, run } = useAction();
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Tenant | null>(null);
  const [invite, setInvite] = useState<{ email: string; link: string } | null>(null);

  const remove = (t: Tenant) => {
    const answer = window.prompt(`Mandant „${t.name}“ mit allen Daten endgültig löschen? Zum Bestätigen den Slug „${t.slug}“ eingeben.`);
    if (answer !== t.slug) return;
    void run(async () => {
      await del(`/tenants/${t.id}`);
      await reload();
      await reloadAuth();
    });
  };

  const switchTo = (t: Tenant) => {
    void run(() => selectTenant(t.slug));
  };

  return (
    <>
      <PageHead
        title="Mandanten"
        sub="Jeder Kunde ist ein Mandant mit eigenen Use-Cases, Zielsystemen und Benutzern."
      >
        <button className="btn" onClick={() => setCreating(true)}>Neuer Mandant</button>
      </PageHead>

      {error && <Alert>{error}</Alert>}
      {actionError && <Alert>{actionError}</Alert>}
      {loading && !tenants && <Loading />}

      {tenants && tenants.length === 0 && <Empty>Noch keine Mandanten.</Empty>}
      {tenants && tenants.length > 0 && (
        <div className="card flat">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Slug</th>
                <th>Art</th>
                <th>Aktiv</th>
                <th>Erstellt</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {tenants.map((t) => (
                <tr key={t.id}>
                  <td>{t.name}{tenant?.id === t.id && <span className="faint small"> (aktuell)</span>}</td>
                  <td><span className="mono">{t.slug}</span></td>
                  <td>{t.is_sandbox ? <span className="badge">Sandbox</span> : <span className="badge te">Mandant</span>}</td>
                  <td><span className={`badge ${t.active ? "ok" : "err"}`}>{t.active ? "aktiv" : "inaktiv"}</span></td>
                  <td>{formatDate(t.created_at)}</td>
                  <td style={{ textAlign: "right", whiteSpace: "nowrap" }}>
                    <div className="row end" style={{ gap: 6, flexWrap: "nowrap" }}>
                      <button
                        className="btn ghost small"
                        disabled={busy || tenant?.id === t.id}
                        onClick={() => switchTo(t)}
                      >
                        Wechseln
                      </button>
                      <button className="btn ghost small" onClick={() => setEditing(t)}>Bearbeiten</button>
                      <button className="btn danger small" disabled={busy} onClick={() => remove(t)}>Löschen</button>
                    </div>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {creating && (
        <CreateTenantModal
          onClose={() => setCreating(false)}
          onCreated={async (link) => {
            setCreating(false);
            if (link) setInvite(link);
            await reload();
            await reloadAuth();
          }}
        />
      )}
      {invite && <InviteLinkModal invite={invite} onClose={() => setInvite(null)} />}
      {editing && (
        <EditTenantModal
          tenant={editing}
          onClose={() => setEditing(null)}
          onSaved={async () => {
            setEditing(null);
            await reload();
            await reloadAuth();
          }}
        />
      )}
    </>
  );
}

function CreateTenantModal({ onClose, onCreated }: { onClose: () => void; onCreated: (invite: { email: string; link: string } | null) => Promise<void> }) {
  const { config } = useAuth();
  const passwordMode = config?.mode === "password";
  const [name, setName] = useState("");
  const [slug, setSlug] = useState("");
  const [slugTouched, setSlugTouched] = useState(false);
  const [adminEmail, setAdminEmail] = useState("");
  const [adminPassword, setAdminPassword] = useState("");
  const { busy, error, setError, run } = useAction();

  const changeName = (value: string) => {
    setName(value);
    if (!slugTouched) setSlug(slugify(value));
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    // Ohne gültiges Passwort würde das Backend den Mandanten anlegen und dann den Admin verwerfen.
    if (passwordMode && adminEmail.trim() && adminPassword.length < MIN_PASSWORD) {
      setError(`Passwort des ersten Admins: mindestens ${MIN_PASSWORD} Zeichen`);
      return;
    }
    void run(async () => {
      const created = await post<Tenant & { invite_link?: string }>("/tenants", {
        name: name.trim(),
        slug: slug.trim(),
        admin_email: adminEmail.trim() || undefined,
        admin_password: passwordMode && adminEmail.trim() ? adminPassword : undefined,
      });
      await onCreated(created.invite_link ? { email: adminEmail.trim(), link: created.invite_link } : null);
    });
  };

  return (
    <Modal title="Neuer Mandant" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <label className="field">
          Name
          <input value={name} onChange={(e) => changeName(e.target.value)} minLength={2} required autoFocus />
        </label>
        <label className="field">
          Slug <span className="hint">Kleinbuchstaben, Ziffern und Bindestrich</span>
          <input
            className="mono"
            value={slug}
            onChange={(e) => {
              setSlugTouched(true);
              setSlug(e.target.value);
            }}
            pattern="[a-z0-9][a-z0-9\-]{1,40}"
            required
          />
        </label>
        <div className="card flat" style={{ padding: 14, background: "var(--sf)" }}>
          <div className="stack">
            <span className="small" style={{ fontWeight: 600, color: "var(--mute)" }}>
              Erster Admin <span className="faint">(optional)</span>
            </span>
            <label className="field">
              E-Mail
              <input type="email" value={adminEmail} onChange={(e) => setAdminEmail(e.target.value)} />
            </label>
            {passwordMode ? (
              <label className="field">
                Passwort <span className="hint">mindestens {MIN_PASSWORD} Zeichen</span>
                <input
                  type="password"
                  autoComplete="new-password"
                  value={adminPassword}
                  onChange={(e) => setAdminPassword(e.target.value)}
                  disabled={!adminEmail.trim()}
                />
              </label>
            ) : (
              <span className="muted small">Die Person bekommt einen Einladungslink, den du weitergibst.</span>
            )}
          </div>
        </div>
        <Alert>{error}</Alert>
        <div className="row end">
          <button type="button" className="btn ghost" onClick={onClose}>Abbrechen</button>
          <button className="btn" type="submit" disabled={busy}>{busy ? "Lege an …" : "Anlegen"}</button>
        </div>
      </form>
    </Modal>
  );
}

function EditTenantModal({ tenant, onClose, onSaved }: { tenant: Tenant; onClose: () => void; onSaved: () => Promise<void> }) {
  const [name, setName] = useState(tenant.name);
  const [active, setActive] = useState(tenant.active);
  const { busy, error, run } = useAction();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      await patch(`/tenants/${tenant.id}`, { name: name.trim(), active });
      await onSaved();
    });
  };

  return (
    <Modal title="Mandant bearbeiten" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <div className="kv">
          <dt>Slug</dt>
          <dd className="mono">{tenant.slug}</dd>
        </div>
        <label className="field">
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} minLength={2} required />
        </label>
        <label className="check">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
          Aktiv
        </label>
        <Alert>{error}</Alert>
        <div className="row end">
          <button type="button" className="btn ghost" onClick={onClose}>Abbrechen</button>
          <button className="btn" type="submit" disabled={busy}>{busy ? "Speichere …" : "Speichern"}</button>
        </div>
      </form>
    </Modal>
  );
}
