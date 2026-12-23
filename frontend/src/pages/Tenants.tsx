import { useState, type FormEvent } from "react";
import { del, formatDate, get, patch, post, type Tenant } from "../api";
import { useAuth } from "../auth";
import { SkeletonTable } from "../components/motion";
import { AsyncButton, useAsyncSubmit } from "../components/motion";
import { Alert, Empty, Field, Loading, Modal, PageHead, useAction, useConfirm, useLoad, useToast } from "../components/ui";
import { checkEmail, checkName, checkPassword, checkSlug, errorsOf } from "../validation";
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
  const confirm = useConfirm();
  const toast = useToast();
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<Tenant | null>(null);
  const [invite, setInvite] = useState<{ email: string; link: string } | null>(null);

  const remove = async (t: Tenant) => {
    const ok = await confirm({
      title: `Mandant „${t.name}“ löschen?`,
      message: "Alle Anwendungsfälle, Vorgänge, Mitgliedschaften, Schlüssel und Daten im Demo-Zielsystem werden endgültig gelöscht.",
      confirmLabel: "Endgültig löschen",
      danger: true,
      requireText: t.slug,
    });
    if (!ok) return;
    const done = await run(async () => {
      await del(`/tenants/${t.id}`);
      await reload();
      await reloadAuth();
      return true;
    });
    if (done) toast(`Mandant „${t.name}“ gelöscht.`);
  };

  const switchTo = (t: Tenant) => {
    return run(() => selectTenant(t.slug));
  };

  return (
    <>
      <PageHead
        title="Mandanten"
        sub="Jeder Kunde ist ein Mandant mit eigenen Anwendungsfällen, Zielsystemen und Mitgliedern."
      >
        <button className="btn" onClick={() => setCreating(true)}>Neuer Mandant</button>
      </PageHead>

      {error && <Alert>{error}</Alert>}
      {actionError && <Alert>{actionError}</Alert>}
      {loading && !tenants && <Loading what="Mandanten" skeleton={<SkeletonTable rows={4} cols={4} />} />}

      {tenants && tenants.length === 0 && <Empty>Noch keine Mandanten.</Empty>}
      {tenants && tenants.length > 0 && (
        <div className="card flat">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Kürzel</th>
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
                        aria-label={`Zu „${t.name}“ wechseln`}
                        onClick={() => switchTo(t)}
                      >
                        Wechseln
                      </button>
                      <button className="btn ghost small" aria-label={`Mandant „${t.name}“ bearbeiten`} onClick={() => setEditing(t)}>Bearbeiten</button>
                      <button className="btn danger small" disabled={busy} aria-label={`Mandant „${t.name}“ löschen`} onClick={() => void remove(t)}>Löschen</button>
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
  const [errors, setErrors] = useState<Partial<Record<"name" | "slug" | "email" | "password", string>>>({});
  const action = useAction();
  const { error, run } = action;

  const changeName = (value: string) => {
    setName(value);
    if (!slugTouched) setSlug(slugify(value));
  };

  const submit = (e: FormEvent) => {
    e.preventDefault();
    // Ohne gültiges Passwort würde das Backend den Mandanten anlegen und dann den Admin verwerfen.
    const problems = errorsOf({
      name: checkName(name),
      slug: checkSlug(slug),
      email: checkEmail(adminEmail, { required: false }),
      password: passwordMode && adminEmail.trim() ? checkPassword(adminPassword, MIN_PASSWORD) : null,
    });
    setErrors(problems);
    if (Object.keys(problems).length) return;
    return run(async () => {
      const created = await post<Tenant & { invite_link?: string }>("/tenants", {
        name: name.trim(),
        slug: slug.trim(),
        admin_email: adminEmail.trim() || undefined,
        admin_password: passwordMode && adminEmail.trim() ? adminPassword : undefined,
      });
      await onCreated(created.invite_link ? { email: adminEmail.trim(), link: created.invite_link } : null);
    });
  };

  const submitting = useAsyncSubmit(submit, action);
  return (
    <Modal title="Neuer Mandant" onClose={onClose}>
      <form className="stack" noValidate onSubmit={submitting.onSubmit}>
        <Field label="Name" error={errors.name}>
          <input value={name} onChange={(e) => changeName(e.target.value)} autoFocus />
        </Field>
        <Field label="Kürzel" hint="Kleinbuchstaben, Ziffern und Bindestrich; erscheint in Adressen und im Protokoll." error={errors.slug}>
          <input
            className="mono"
            value={slug}
            onChange={(e) => {
              setSlugTouched(true);
              setSlug(e.target.value);
            }}
          />
        </Field>
        <div className="card flat" style={{ padding: 14, background: "var(--sf)" }}>
          <div className="stack">
            <span className="small" style={{ fontWeight: 600, color: "var(--mute)" }}>
              Erster Admin <span className="faint">(optional)</span>
            </span>
            <Field label="E-Mail" error={errors.email}>
              <input type="email" value={adminEmail} onChange={(e) => setAdminEmail(e.target.value)} />
            </Field>
            {passwordMode ? (
              <Field label="Passwort" hint={`Mindestens ${MIN_PASSWORD} Zeichen.`} error={errors.password}>
                <input
                  type="password"
                  autoComplete="new-password"
                  value={adminPassword}
                  onChange={(e) => setAdminPassword(e.target.value)}
                  disabled={!adminEmail.trim()}
                />
              </Field>
            ) : (
              <span className="muted small">Die Person bekommt einen Einladungslink, den du weitergibst.</span>
            )}
          </div>
        </div>
        <Alert>{error}</Alert>
        <div className="row end">
          <button type="button" className="btn ghost" onClick={onClose}>Abbrechen</button>
          <AsyncButton className="btn" type="submit" control={submitting.control} action={action} pendingLabel="Wird angelegt …" successLabel="Angelegt">Anlegen</AsyncButton>
        </div>
      </form>
    </Modal>
  );
}

function EditTenantModal({ tenant, onClose, onSaved }: { tenant: Tenant; onClose: () => void; onSaved: () => Promise<void> }) {
  const [name, setName] = useState(tenant.name);
  const [active, setActive] = useState(tenant.active);
  const [nameError, setNameError] = useState<string | null>(null);
  const action = useAction();
  const { error, run } = action;
  const confirm = useConfirm();

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    const problem = checkName(name);
    setNameError(problem);
    if (problem) return;
    if (tenant.active && !active && !(await confirm({
      title: "Mandant deaktivieren?",
      message: "Alle Mitglieder werden abgemeldet und kommen erst wieder hinein, wenn der Mandant aktiv ist.",
      confirmLabel: "Deaktivieren",
      danger: true,
    }))) return;
    return run(async () => {
      await patch(`/tenants/${tenant.id}`, { name: name.trim(), active });
      await onSaved();
    });
  };

  const submitting = useAsyncSubmit(submit, action);
  return (
    <Modal title="Mandant bearbeiten" onClose={onClose}>
      <form className="stack" noValidate onSubmit={submitting.onSubmit}>
        <div className="kv">
          <dt>Kürzel</dt>
          <dd className="mono">{tenant.slug}</dd>
        </div>
        <Field label="Name" error={nameError}>
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </Field>
        <label className="check">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
          Aktiv
        </label>
        <Alert>{error}</Alert>
        <div className="row end">
          <button type="button" className="btn ghost" onClick={onClose}>Abbrechen</button>
          <AsyncButton className="btn" type="submit" control={submitting.control} action={action} pendingLabel="Wird gespeichert …" successLabel="Gespeichert">Speichern</AsyncButton>
        </div>
      </form>
    </Modal>
  );
}
