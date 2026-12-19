import { useState, type FormEvent } from "react";
import { formatDate, get, patch, post, ROLE_LABEL, type Role, type User } from "../api";
import { useAuth } from "../auth";
import { Alert, Empty, Loading, Modal, PageHead, useAction, useLoad } from "../components/ui";

const MIN_PASSWORD = 10;
const PASSWORD_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZabcdefghijkmnopqrstuvwxyz23456789";
// Benutzer werden über die Verwaltung nur als Admin oder Prüfer angelegt; Superadmins lehnt das Backend ab.
const ASSIGNABLE_ROLES: Role[] = ["admin", "reviewer"];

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

export default function Users() {
  const { me } = useAuth();
  const { data: users, error, loading, reload } = useLoad(() => get<User[]>("/users"), []);
  const [creating, setCreating] = useState(false);
  const [editing, setEditing] = useState<User | null>(null);

  return (
    <>
      <PageHead title="Benutzer">
        <button className="btn" onClick={() => setCreating(true)}>Neuer Benutzer</button>
      </PageHead>

      {error && <Alert>{error}</Alert>}
      {loading && !users && <Loading />}

      {users && users.length === 0 && <Empty>Noch keine Benutzer.</Empty>}
      {users && users.length > 0 && (
        <div className="card flat">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>E-Mail</th>
                <th>Rolle</th>
                <th>Aktiv</th>
                <th>Letzte Anmeldung</th>
                <th></th>
              </tr>
            </thead>
            <tbody>
              {users.map((u) => (
                <tr key={u.id}>
                  <td>{u.name || "–"}{me?.user.id === u.id && <span className="faint small"> (Sie)</span>}</td>
                  <td>{u.email}</td>
                  <td><span className="badge te">{ROLE_LABEL[u.role] ?? u.role}</span></td>
                  <td><span className={`badge ${u.active ? "ok" : "err"}`}>{u.active ? "ja" : "nein"}</span></td>
                  <td>{formatDate(u.last_login_at)}</td>
                  <td style={{ textAlign: "right" }}>
                    <button className="btn ghost small" onClick={() => setEditing(u)}>Bearbeiten</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}

      {creating && (
        <CreateUserModal
          onClose={() => setCreating(false)}
          onCreated={async () => {
            setCreating(false);
            await reload();
          }}
        />
      )}
      {editing && (
        <EditUserModal
          user={editing}
          onClose={() => setEditing(null)}
          onSaved={async () => {
            setEditing(null);
            await reload();
          }}
        />
      )}
    </>
  );
}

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
    <Modal title="Neuer Benutzer" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <label className="field">
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} autoFocus />
        </label>
        <label className="field">
          E-Mail
          <input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required />
        </label>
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
          <div>
            <button type="button" className="btn ghost small" onClick={() => setPassword(randomPassword())}>
              Zufällig erzeugen
            </button>
          </div>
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

function EditUserModal({ user, onClose, onSaved }: { user: User; onClose: () => void; onSaved: () => Promise<void> }) {
  const { me } = useAuth();
  const isSelf = me?.user.id === user.id;
  const [name, setName] = useState(user.name);
  const [role, setRole] = useState<Role>(user.role);
  const [active, setActive] = useState(user.active);
  const [password, setPassword] = useState("");
  const { busy, error, setError, run } = useAction();

  const submit = (e: FormEvent) => {
    e.preventDefault();
    if (password && password.length < MIN_PASSWORD) {
      setError(`Passwort: mindestens ${MIN_PASSWORD} Zeichen`);
      return;
    }
    void run(async () => {
      await patch(`/users/${user.id}`, {
        name: name.trim(),
        role,
        active,
        ...(password ? { password } : {}),
      });
      await onSaved();
    });
  };

  return (
    <Modal title="Benutzer bearbeiten" onClose={onClose}>
      <form className="stack" onSubmit={submit}>
        <p className="muted small">{user.email}</p>
        <label className="field">
          Name
          <input value={name} onChange={(e) => setName(e.target.value)} />
        </label>
        <label className="field">
          Rolle
          <select value={role} onChange={(e) => setRole(e.target.value as Role)} disabled={isSelf}>
            {ASSIGNABLE_ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
          </select>
        </label>
        <label className="check">
          <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} disabled={isSelf} />
          Aktiv
        </label>
        {isSelf && <p className="faint small">Den eigenen Benutzer kann man nicht selbst deaktivieren oder die Rolle ändern.</p>}
        <label className="field">
          Neues Passwort <span className="hint">optional, mindestens {MIN_PASSWORD} Zeichen</span>
          <input type="password" autoComplete="new-password" value={password} onChange={(e) => setPassword(e.target.value)} />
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
