import { useState } from "react";
import { appUrl } from "../api";
import { useAuth } from "../auth";
import { LegalFooter, ProtoHint } from "../components/Legal";
import { AsyncButton } from "../components/motion";
import { Alert, useAction } from "../components/ui";

/** Einmalige Zustimmung zu den Nutzungsbedingungen von Inbound Lab (je Version). */
export default function Terms() {
  const { me, acceptTerms, logout } = useAuth();
  const action = useAction();
  const { error, run } = action;
  const [read, setRead] = useState(false);
  if (!me) return null;
  const again = !!me.terms.accepted_version;

  return (
    <div className="center-page">
      <div className="card stack">
        <div className="logo"><i />Inbound Lab</div>
        <h1>{again ? "Geänderte Nutzungsbedingungen" : "Willkommen bei Inbound Lab"}</h1>
        <p>
          {again
            ? "Die Nutzungsbedingungen haben sich geändert. Bitte lies sie und stimme zu, um weiterzuarbeiten."
            : "Bevor es losgeht: Bitte lies die Nutzungsbedingungen und die Datenschutzhinweise für Inbound Lab. Nach deiner Zustimmung legen wir dir eine eigene Sandbox mit Beispielen an."}
        </p>
        <ul className="stack tight" style={{ margin: 0, paddingLeft: 20 }}>
          <li><a href={appUrl("agb")} target="_blank" rel="noopener">Nutzungsbedingungen für den Inbound-Lab-Prototyp</a></li>
          <li><a href={appUrl("datenschutz")} target="_blank" rel="noopener">Datenschutzhinweise für Inbound Lab</a></li>
        </ul>
        <ProtoHint />
        <label className="row" style={{ alignItems: "flex-start", gap: 10 }}>
          <input type="checkbox" checked={read} onChange={(e) => setRead(e.target.checked)} style={{ marginTop: 4 }} />
          <span>Ich habe die Nutzungsbedingungen (Stand {formatVersion(me.terms.version)}) gelesen und akzeptiere sie.</span>
        </label>
        <Alert>{error}</Alert>
        <div className="row between">
          <button className="btn ghost" onClick={() => void logout()}>Abmelden</button>
          <AsyncButton className="btn" action={action} disabled={!read} onClick={() => run(acceptTerms)}
                       pendingLabel="Wird gespeichert …" successLabel="Akzeptiert">
            Akzeptieren
          </AsyncButton>
        </div>
        <p className="faint small">
          Du willst nicht zustimmen? Dann kannst du dich abmelden oder dein <a href={appUrl("konto")}>Konto löschen</a>.
        </p>
        <LegalFooter />
      </div>
    </div>
  );
}

function formatVersion(version: string): string {
  const match = /^(\d{4})-(\d{2})-(\d{2})$/.exec(version);
  return match ? `${match[3]}.${match[2]}.${match[1]}` : version;
}
