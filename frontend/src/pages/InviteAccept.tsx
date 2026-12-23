import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { ApiError, formatDate, post, ROLE_LABEL, type Role } from "../api";
import { useAuth } from "../auth";
import { clearInvite, pendingInvite } from "../invite";
import { LegalFooter } from "../components/Legal";
import { AsyncButton } from "../components/motion";
import { Alert, Loading, useAction } from "../components/ui";

interface InviteInfo {
  tenant_name: string; role: Role; expires_at: string; email_matches: boolean; email_verified: boolean; already_member: boolean;
}

const UNVERIFIED =
  "Bitte mit Google anmelden oder E-Mail-Adresse bestätigen. Einladungen kann nur annehmen, wessen E-Mail-Adresse " +
  "bei RAUM5 bestätigt ist. Melde dich danach neu an und öffne den Einladungslink noch einmal.";

const PROBLEMS: Record<string, string> = {
  invite_invalid: "Diese Einladung gibt es nicht (mehr). Prüfe den Link oder bitte um eine neue Einladung.",
  invite_expired: "Diese Einladung ist abgelaufen. Bitte um eine neue Einladung.",
  invite_used: "Diese Einladung wurde schon angenommen.",
  invite_revoked: "Diese Einladung wurde zurückgezogen.",
  invite_email_mismatch: "Die Einladung gilt für eine andere E-Mail-Adresse als die deines Kontos.",
  email_unverified: UNVERIFIED,
};

function describe(e: unknown): string {
  if (e instanceof ApiError) return PROBLEMS[e.code ?? ""] ?? e.message;
  return e instanceof Error ? e.message : String(e);
}

const INVALID_LINK = "Link ungültig, bitte neuen Link anfordern.";
// Nach diesen Antworten ist das Token verbraucht oder unbrauchbar
const FINAL = new Set(["invite_invalid", "invite_expired", "invite_used", "invite_revoked"]);

function forgetIfFinal(e: unknown): void {
  if (e instanceof ApiError && FINAL.has(e.code ?? "")) clearInvite();
}

/** /einladung#<token> – Ansehen und Annehmen einer Einladung (angemeldet). Das Token liegt im sessionStorage. */
export default function InviteAccept({ legacy = false }: { legacy?: boolean }) {
  const [token] = useState(() => (legacy ? null : pendingInvite()));
  const { me, selectTenant, logout } = useAuth();
  const navigate = useNavigate();
  const [info, setInfo] = useState<InviteInfo | null>(null);
  const [problem, setProblem] = useState<string | null>(token ? null : INVALID_LINK);
  const action = useAction();
  const { error, run } = action;

  useEffect(() => {
    if (!token) return;
    post<InviteInfo>("/invites/lookup", { token }).then(setInfo).catch((e) => {
      forgetIfFinal(e);
      setProblem(describe(e));
    });
  }, [token]);

  const accept = () =>
    run(async () => {
      try {
        const result = await post<{ tenant: { slug: string } }>("/invites/accept", { token });
        clearInvite();
        await selectTenant(result.tenant.slug);
        navigate("/", { replace: true });
      } catch (e) {
        forgetIfFinal(e);
        throw new Error(describe(e));
      }
    });

  return (
    <div className="center-page">
      <div className="card stack">
        <div className="logo"><i />Inbound Lab</div>
        <h1>Einladung</h1>
        {!info && !problem && <Loading />}
        <Alert>{problem}</Alert>
        {info && (
          <>
            <p>
              Du wurdest als <b>{ROLE_LABEL[info.role]}</b> in <b>{info.tenant_name}</b> eingeladen.
              Die Einladung gilt bis {formatDate(info.expires_at)}.
            </p>
            {info.already_member && <Alert kind="info">Du bist dort schon Mitglied.</Alert>}
            {!info.email_matches && (
              <Alert kind="warn">
                Die Einladung gilt für eine andere E-Mail-Adresse. Du bist als {me?.user.email} angemeldet.
                Melde dich mit dem passenden Konto an.
              </Alert>
            )}
            {info.email_matches && !info.email_verified && <Alert kind="warn">{UNVERIFIED}</Alert>}
            <Alert>{error}</Alert>
            <div className="row between">
              {info.email_matches && info.email_verified
                ? <Link className="btn ghost" to="/" onClick={clearInvite}>Später</Link>
                : <button className="btn ghost" onClick={() => void logout()}>Abmelden</button>}
              <AsyncButton className="btn" action={action} onClick={accept} disabled={!info.email_matches || !info.email_verified}
                           pendingLabel="Wird angenommen …" successLabel="Angenommen">
                Einladung annehmen
              </AsyncButton>
            </div>
          </>
        )}
        {problem && <div className="row end"><Link className="btn ghost" to="/">Zur Übersicht</Link></div>}
        <LegalFooter />
      </div>
    </div>
  );
}
