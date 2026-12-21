import { useState, type FormEvent } from "react";
import { del, formatDate, get, patch, post, ROLE_LABEL, type Invite, type Member, type Role } from "../api";
import { useAuth } from "../auth";
import { Alert, Empty, Loading, Modal, PageHead, useAction, useLoad } from "../components/ui";

// Mitglieder sind Admins oder Prüfer; Superadmins verwaltet nur RAUM5.
const ASSIGNABLE_ROLES: Role[] = ["admin", "reviewer"];
const MIN_PASSWORD = 10;
const PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789";
const INVITE_STATUS: Record<string, { label: string; kind: string }> = {
  pending: { label: "offen", kind: "te" },
  accepted: { label: "angenommen", kind: "ok" },
  revoked: { label: "zurückgezogen", kind: "" },
  expired: { label: "abgelaufen", kind: "warn" },
};
const PROVIDER_LABEL: Record<string, string> = { kunden: "RAUM5-Konto", staff: "RAUM5-Team", password: "Passwort" };

/** Zufälliges Passwort mit crypto.getRandomValues; Rejection-Sampling gegen Verzerrung. */
function randomPassword(length = 16): string {
  const limit = 256 - (256 % PASSWORD_ALPHABET.length);
  const byte = new Uint8Array(1);
  let out = "";
  while (out.length < length) {
    crypto.getRandomValues(byte);
    if (byte[0] < limit) out += PASSWORD_ALPHABET[byte[0] % PASSWORD_ALPHABET.length];
  }
  return out;
}

export default function Members() {
  const { me, tenant, config } = useAuth();
  const members = useLoad(() => get<Member[]>("/members"), [tenant?.id]);
  const invites = useLoad(() => get<Invite[]>("/invites"), [tenant?.id]);
  const { error: actionError, run } = useAction();
  const [inviting, setInviting] = useState(false);
  const [creating, setCreating] = useState(false);
  const [link, setLink] = useState<Invite | null>(null);
  const passwordMode = config?.mode === "password";

  const changeRole = (m: Member, role: Role) =>
    void run(async () => {
      await patch(`/members/${m.user_id}`, { role });
      await members.reload();
    });
  const remove = (m: Member) => {
    const self = m.user_id === me?.user.id;
    const text = self
      ? `Dich selbst aus „${tenant?.name}“ entfernen? Du verlierst danach den Zugriff.`
      : `${m.name || m.email} aus „${tenant?.name}“ entfernen?`;
    if (!window.confirm(text)) return;
    void run(async () => {
      await del(`/members/${m.user_id}`);
      if (self) window.location.reload();
      else await members.reload();
    });
  };
  const revoke = (i: Invite) => {
    if (!window.confirm(`Einladung an ${i.email} zurückziehen? Der Link funktioniert danach nicht mehr.`)) return;
    void run(async () => {
      await del(`/invites/${i.id}`);
      await invites.reload();
    });
  };

  return (
    <>
      <PageHead title="Mitglieder" sub={tenant ? `Wer in „${tenant.name}“ arbeiten darf.` : undefined}>
        {passwordMode && <button className="btn ghost" onClick={() => setCreating(true)}>Benutzer mit Passwort</button>}
        <button className="btn" onClick={() => setInviting(true)}>Einladen</button>
      </PageHead>

      {actionError && <Alert>{actionError}</Alert>}
      {members.error && <Alert>{members.error}</Alert>}
      {members.loading && !members.data && <Loading />}
      {members.data && (
        <div className="card flat">
          <table>
            <thead>
              <tr><th>Name</th><th>E-Mail</th><th>Anmeldung über</th><th>Rolle</th><th>Letzte Anmeldung</th><th></th></tr>
            </thead>
            <tbody>
              {members.data.map((m) => (
                <tr key={m.user_id}>
                  <td>{m.name || "–"}{me?.user.id === m.user_id && <span className="faint small"> (du)</span>}</td>
                  <td>{m.email}</td>
                  <td className="muted">{PROVIDER_LABEL[m.provider] ?? m.provider}</td>
                  <td>
                    <select value={m.role} onChange={(e) => changeRole(m, e.target.value as Role)} aria-label={`Rolle von ${m.email}`}>
                      {ASSIGNABLE_ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
                    </select>
                  </td>
                  <td>{formatDate(m.last_login_at)}</td>
                  <td style={{ textAlign: "right" }}>
                    <button className="btn danger small" onClick={() => remove(m)}>Entfernen</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      <div className="page-head" style={{ marginTop: 32 }}>
        <div>
          <h2>Einladungen</h2>
          <p className="sub">Ein Link pro Person, 7 Tage gültig und nur einmal nutzbar. Er gilt nur für die eingeladene E-Mail-Adresse.</p>
        </div>
      </div>
      {invites.error && <Alert>{invites.error}</Alert>}
      {invites.data && invites.data.length === 0 && <div className="card"><Empty title="Noch keine Einladungen">Lade Kolleginnen und Kollegen ein, um gemeinsam zu prüfen.</Empty></div>}
      {invites.data && invites.data.length > 0 && (
        <div className="card flat">
          <table>
            <thead><tr><th>E-Mail</th><th>Rolle</th><th>Status</th><th>Erstellt</th><th>Gültig bis</th><th></th></tr></thead>
            <tbody>
              {invites.data.map((i) => (
                <tr key={i.id}>
                  <td>{i.email}</td>
                  <td>{ROLE_LABEL[i.role]}</td>
                  <td><span className={`badge ${INVITE_STATUS[i.status]?.kind ?? ""}`}>{INVITE_STATUS[i.status]?.label ?? i.status}</span></td>
                  <td>{formatDate(i.created_at)}</td>
                  <td>{formatDate(i.expires_at)}</td>
                  <td style={{ textAlign: "right" }}>
                    {i.status === "pending" && <button className="btn danger small" onClick={() => revoke(i)}>Zurückziehen</button>}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {inviting && (
        <InviteModal
          onClose={() => setInviting(false)}
          onCreated={async (invite) => {
            setInviting(false);
            setLink(invite);
            await invites.reload();
          }}
        />
      )}
      {link && <InviteLinkModal invite={link} onClose={() => setLink(null)} />}
      {creating && (
        <CreateUserModal
          onClose={() => setCreating(false)}
          onCreated={async () => {
            setCreating(false);
            await members.reload();
          }}
        />
      )}
    </>
  );
}

function InviteModal({ onClose, onCreated }: { onClose: () => void; onCreated: (invite: Invite) => Promise<void> }) {
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("reviewer");
  const { busy, error, run } = useAction();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    void run(async () => {
      const invite = await post<Invite>("/invites", { email: email.trim(), role });
      await onCreated(invite);
    });
  };

  return (
    <Modal title="Einladen" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <label className="field">
          E-Mail <span className="hint">muss zum RAUM5-Konto der Person passen</span>
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus />
        </label>
        <label className="field">
          Rolle
          <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {ASSIGNABLE_ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
          </select>
        </label>
        <p className="muted small">Inbound Lab verschickt keine Mails. Du bekommst einen Link, den du selbst weitergibst.</p>
        <Alert>{error}</Alert>
        <div className="row end">
          <button type="button" className="btn ghost" onClick={onClose}>Abbrechen</button>
          <button className="btn" type="submit" disabled={busy}>{busy ? "Erzeuge …" : "Link erzeugen"}</button>
        </div>
      </form>
    </Modal>
  );
}

export function InviteLinkModal({ invite, onClose }: { invite: { email: string; link?: string }; onClose: () => void }) {
  const [copied, setCopied] = useState(false);
  const copy = () => {
    if (!invite.link) return;
    navigator.clipboard?.writeText(invite.link).then(() => setCopied(true)).catch(() => setCopied(false));
  };
  return (
    <Modal title="Einladungslink" onClose={onClose}>
      <div className="stack">
        <p>Gib diesen Link an <b>{invite.email}</b> weiter. Er wird nur jetzt angezeigt.</p>
        <div className="copy-row">
          <input readOnly value={invite.link ?? ""} onFocus={(e) => e.currentTarget.select()} aria-label="Einladungslink" />
          <button className="btn ghost" onClick={copy}>{copied ? "Kopiert" : "Kopieren"}</button>
        </div>
        <div className="row end"><button className="btn" onClick={onClose}>Fertig</button></div>
      </div>
    </Modal>
  );
}

/** Nur in der lokalen Entwicklung (Passwort-Modus). */
function CreateUserModal({ onClose, onCreated }: { onClose: () => void; onCreated: () => Promise<void> }) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("reviewer");
  const [password, setPassword] = useState("");
  const { busy, error, setError, run } = useAction();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password.length < MIN_PASSWORD) {
      setError(`Passwort: mindestens ${MIN_PASSWORD} Zeichen`);
      return;
    }
    void run(async () => {
      await post("/users", { email: email.trim(), name: name.trim(), role, password });
      await onCreated();
    });
  };

  return (
    <Modal title="Benutzer mit Passwort" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <Alert kind="info">Nur für die lokale Entwicklung. Im Betrieb melden sich alle über Keycloak an.</Alert>
        <label className="field">Name<input value={name} onChange={(e) => setName(e.target.value)} autoFocus /></label>
        <label className="field">E-Mail<input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></label>
        <label className="field">
          Rolle
          <select value={role} onChange={(e) => setRole(e.target.value as Role)}>
            {ASSIGNABLE_ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
          </select>
        </label>
        <div className="stack tight">
          <label className="field">
            Passwort <span className="hint">mindestens {MIN_PASSWORD} Zeichen</span>
            <input type="text" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} required />
          </label>
          <div><button type="button" className="btn ghost small" onClick={() => setPassword(randomPassword())}>Zufällig erzeugen</button></div>
        </div>
        <Alert>{error}</Alert>
        <div className="row end">
          <button type="button" className="btn ghost" onClick={onClose}>Abbrechen</button>
          <button className="btn" type="submit" disabled={busy}>{busy ? "Speichere …" : "Anlegen"}</button>
        </div>
      </form>
    </Modal>
  );
}
