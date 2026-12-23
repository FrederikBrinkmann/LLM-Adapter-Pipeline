import { useState, type FormEvent } from "react";
import { del, formatDate, get, patch, post, ROLE_LABEL, type Invite, type Member, type Role } from "../api";
import { useAuth } from "../auth";
import { SkeletonTable } from "../components/motion";
import { AsyncButton, useAsyncSubmit } from "../components/motion";
import { Alert, CopyButton, Empty, Field, Loading, Modal, PageHead, useAction, useConfirm, useLoad, useToast } from "../components/ui";
import { checkEmail, checkPassword, errorsOf } from "../validation";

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
  const confirm = useConfirm();
  const toast = useToast();
  const [inviting, setInviting] = useState(false);
  const [creating, setCreating] = useState(false);
  const [link, setLink] = useState<Invite | null>(null);
  const passwordMode = config?.mode === "password";

  const changeRole = async (m: Member, role: Role) => {
    const done = await run(async () => {
      await patch(`/members/${m.user_id}`, { role });
      await members.reload();
      return true;
    });
    if (done) toast(`${m.name || m.email} ist jetzt ${ROLE_LABEL[role]}. Die neue Rolle gilt ab der nächsten Anmeldung.`);
  };
  const remove = async (m: Member) => {
    const self = m.user_id === me?.user.id;
    const ok = await confirm(self
      ? { title: "Dich selbst entfernen?", message: `Du verlierst danach den Zugriff auf „${tenant?.name}“.`, confirmLabel: "Mich entfernen", danger: true }
      : { title: "Mitglied entfernen?", message: `${m.name || m.email} verliert den Zugriff auf „${tenant?.name}“ und wird abgemeldet.`, confirmLabel: "Entfernen", danger: true });
    if (!ok) return;
    const done = await run(async () => {
      await del(`/members/${m.user_id}`);
      if (self) window.location.reload();
      else await members.reload();
      return true;
    });
    if (done && !self) toast(`${m.name || m.email} entfernt.`);
  };
  const revoke = async (i: Invite) => {
    const ok = await confirm({ title: "Einladung zurückziehen?", message: `Der Link für ${i.email} funktioniert danach nicht mehr.`, confirmLabel: "Zurückziehen", danger: true });
    if (!ok) return;
    const done = await run(async () => {
      await del(`/invites/${i.id}`);
      await invites.reload();
      return true;
    });
    if (done) toast(`Einladung an ${i.email} zurückgezogen.`);
  };

  return (
    <>
      <PageHead title="Mitglieder" sub={tenant ? `Wer in „${tenant.name}“ arbeiten darf.` : undefined}>
        {passwordMode && <button className="btn ghost" onClick={() => setCreating(true)}>Benutzer mit Passwort</button>}
        <button className="btn" onClick={() => setInviting(true)}>Einladen</button>
      </PageHead>

      {actionError && <Alert>{actionError}</Alert>}
      {members.error && <Alert>{members.error}</Alert>}
      {members.loading && !members.data && <Loading what="Mitglieder" skeleton={<SkeletonTable rows={4} cols={4} />} />}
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
                    <select value={m.role} onChange={(e) => void changeRole(m, e.target.value as Role)} aria-label={`Rolle von ${m.email}`}>
                      {ASSIGNABLE_ROLES.map((r) => <option key={r} value={r}>{ROLE_LABEL[r]}</option>)}
                    </select>
                  </td>
                  <td>{formatDate(m.last_login_at)}</td>
                  <td style={{ textAlign: "right" }}>
                    <button className="btn danger small" aria-label={`${m.name || m.email} entfernen`} onClick={() => void remove(m)}>Entfernen</button>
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
                    {i.status === "pending" && <button className="btn danger small" aria-label={`Einladung an ${i.email} zurückziehen`} onClick={() => void revoke(i)}>Zurückziehen</button>}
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
  const [emailError, setEmailError] = useState<string | null>(null);
  const action = useAction();
  const { error, run } = action;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const problem = checkEmail(email);
    setEmailError(problem);
    if (problem) return;
    return run(async () => {
      const invite = await post<Invite>("/invites", { email: email.trim(), role });
      await onCreated(invite);
    });
  };

  const submitting = useAsyncSubmit(submit, action);
  return (
    <Modal title="Einladen" onClose={onClose}>
      <form className="stack" noValidate onSubmit={submitting.onSubmit}>
        <Field label="E-Mail" hint="Muss zum RAUM5-Konto der Person passen." error={emailError}>
          <input type="email" value={email} onChange={(e) => { setEmail(e.target.value); setEmailError(null); }} autoFocus />
        </Field>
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
          <AsyncButton className="btn" type="submit" control={submitting.control} action={action} pendingLabel="Wird erzeugt …" successLabel="Erzeugt">Link erzeugen</AsyncButton>
        </div>
      </form>
    </Modal>
  );
}

export function InviteLinkModal({ invite, onClose }: { invite: { email: string; link?: string }; onClose: () => void }) {
  return (
    <Modal title="Einladungslink" onClose={onClose}>
      <div className="stack">
        <p>Gib diesen Link an <b>{invite.email}</b> weiter. Er wird nur jetzt angezeigt.</p>
        <div className="copy-row">
          <input readOnly value={invite.link ?? ""} onFocus={(e) => e.currentTarget.select()} aria-label="Einladungslink" />
          <CopyButton value={invite.link ?? ""} label="Link kopieren" className="btn ghost" />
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
  const action = useAction();
  const { error, setError, run } = action;

  const submit = (e: FormEvent) => {
    e.preventDefault();
    const problems = errorsOf({ email: checkEmail(email), password: checkPassword(password, MIN_PASSWORD) });
    if (problems.email || problems.password) {
      setError([problems.email, problems.password].filter(Boolean).join("\n"));
      return;
    }
    return run(async () => {
      await post("/users", { email: email.trim(), name: name.trim(), role, password });
      await onCreated();
    });
  };

  const submitting = useAsyncSubmit(submit, action);
  return (
    <Modal title="Benutzer mit Passwort" onClose={onClose}>
      <form className="stack" noValidate onSubmit={submitting.onSubmit}>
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
          <AsyncButton className="btn" type="submit" control={submitting.control} action={action} pendingLabel="Wird gespeichert …" successLabel="Gespeichert">Anlegen</AsyncButton>
        </div>
      </form>
    </Modal>
  );
}
