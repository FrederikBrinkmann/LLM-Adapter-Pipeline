// Anzeige der Sicherheitsprüfungen eines Vorgangs: Absender-Vertrauen, Verdacht auf Manipulation,
// Spam, Hochrisiko und Datenabfluss-Sperre. Entscheidungen trifft das Backend; hier wird nur erklärt.
import type { ReactNode } from "react";
import {
  ApiError, BANK_RISKS, FLAG_LABEL, INJECTION_LABEL, RISK_LABEL, SECOND_CHANNEL_HINT, type JobDetail, type JobSecurity, type JobSummary, type TrustBadge as Badge,
  type TrustReport,
} from "../api";
import { AsyncButton, InfoTip, type ActionTracker } from "./motion";
import { Alert } from "./ui";

/** Kurze Erklärungen der Fachbegriffe für „Was heißt das?“. */
export const GLOSSARY: Record<string, string> = {
  DKIM: "Digitale Unterschrift des absendenden Mailservers über Kopf und Text. „Passend“ heißt: Sie gehört zur Domain im sichtbaren Absender. Fehlt sie, ist die Mail nicht automatisch gefälscht.",
  SPF: "Liste der Server, die für eine Domain Mails verschicken dürfen. Prüft den Weg der Mail, nicht den sichtbaren Absender.",
  DMARC: "Regel der Absender-Domain, was gelten soll, wenn DKIM und SPF nicht zum sichtbaren Absender passen: none (nur beobachten), quarantine (verdächtig) oder reject (abweisen).",
  TLS: "Verschlüsselung auf dem Weg zwischen den Mailservern. Ohne TLS konnte die Mail unterwegs mitgelesen oder verändert werden. TLS 1.3 ist empfohlen, 1.2 nach BSI noch zulässig.",
  "S/MIME": "Persönliche Signatur mit Zertifikat einer Zertifizierungsstelle. Gültig mit vertrauenswürdiger Kette heißt: Der Inhalt ist unverändert und die Absenderadresse bestätigt.",
  BIMI: "Markenlogo im Postfach, nur bei strenger DMARC-Regel möglich. Mit Zertifikat (VMC) ein Hinweis auf eine geprüfte Marke, sonst nur ein Bild.",
  "Authentication-Results": "Prüfergebnisse, die der eigene Mailserver beim Empfang in die Mail schreibt. Sie zählen nur, wenn seine Kennung (authserv-id) beim Postfach eingetragen ist; sonst könnte der Absender sie fälschen.",
};

/** Begriff mit „Was heißt das?“ daneben. */
export function Term({ name, label }: { name: keyof typeof GLOSSARY | string; label?: string }) {
  return <>{label ?? name}{GLOSSARY[name] && <InfoTip term={name}>{GLOSSARY[name]}</InfoTip>}</>;
}

const TRUST_KIND: Record<string, string> = { trusted: "ok", normal: "", caution: "warn", suspicious: "err" };

/** Kleines Abzeichen für Listen und Kopfzeilen. "unauffällig" ist neutral, nicht verdächtig. */
export function TrustBadge({ trust }: { trust: Badge | null | undefined }) {
  if (!trust) return null;
  return (
    <span className={`badge ${TRUST_KIND[trust.level] ?? ""}`} title={`Absender-Vertrauen: ${trust.score} von 100`}>
      Absender: {trust.label}
    </span>
  );
}

/** Warnung bei Verdacht auf Manipulation (Quarantäne). */
export function InjectionWarning({ job }: { job: JobSummary & { security?: JobSecurity } }) {
  if (!job.injection_suspected) return null;
  const reasons = [...(job.security?.injection?.reasons ?? [])];
  if (job.security?.policy?.llm_reported) reasons.push("llm_reported");
  return (
    <Alert kind="warn">
      <b>Quarantäne: Diese Mail versucht vermutlich, das Sprachmodell zu steuern.</b>
      <div className="small">Die ausgelesenen Werte werden nicht automatisch verwendet; Antworten entstehen nur aus der Vorlage.
        Bitte Werte mit der Mail vergleichen und die Freigabe ausdrücklich bestätigen.</div>
      {reasons.length > 0 && (
        <ul className="small" aria-label="Gründe">{reasons.map((r) => <li key={r}>{INJECTION_LABEL[r] ?? r}</li>)}</ul>
      )}
    </Alert>
  );
}

/** Hinweis für Vorgänge im Spam mit Gründen und der Freigabe "Kein Spam". */
export function SpamNotice({ job, onRelease, action }: { job: JobDetail; onRelease: () => Promise<unknown> | unknown; action?: ActionTracker }) {
  if (job.status !== "spam") return null;
  const signals = job.security?.spam?.signals ?? [];
  return (
    <Alert kind="warn">
      <b>Als Spam/Unerwünscht aussortiert ({job.security?.spam?.score ?? job.spam?.score ?? "?"} Punkte).</b>
      <div className="small">Das Sprachmodell hat diese Mail nicht gesehen, nichts wurde zugestellt oder beantwortet.
        Im Postfach selbst wurde nichts verschoben oder gelöscht.</div>
      {signals.length > 0 && <ul className="small" aria-label="Spam-Gründe">{signals.map((s) => <li key={s.code}>{s.text}</li>)}</ul>}
      <div className="row end"><AsyncButton className="btn small" action={action} onClick={onRelease} pendingLabel="Wird freigegeben …" successLabel="In Bearbeitung">Kein Spam: normal verarbeiten</AsyncButton></div>
    </Alert>
  );
}

/** Hochrisiko-Gründe und auffällige Werte (Feldprüfung). */
export function RiskNotice({ security, fourEyes = true }: { security?: JobSecurity; fourEyes?: boolean }) {
  const risk = security?.policy?.risk ?? [];
  const checks = Object.entries(security?.policy?.checks ?? {});
  if (!risk.length && !checks.length) return null;
  return (
    <Alert kind="warn">
      {risk.length > 0 && <><b>Hohes Risiko: immer durch einen Menschen{fourEyes ? ", mit zwei Freigaben (Vier-Augen-Prinzip)" : ""}</b><ul className="small">{risk.map((r) => <li key={r}>{RISK_LABEL[r] ?? r}</li>)}</ul></>}
      {risk.some((r) => BANK_RISKS.includes(r)) && <p className="small"><b>{SECOND_CHANNEL_HINT}</b></p>}
      {checks.length > 0 && <><b>Werte prüfen</b><ul className="small">{checks.map(([name, flags]) => <li key={name}>{name}: {flags.map((f) => FLAG_LABEL[f] ?? f).join(", ")}</li>)}</ul></>}
    </Alert>
  );
}

function Row({ label, children }: { label: ReactNode; children: ReactNode }) {
  return <><dt>{label}</dt><dd>{children ?? "–"}</dd></>;
}

const RESULT_LABEL: Record<string, string> = {
  pass: "bestanden", fail: "nicht bestanden", softfail: "eher nicht bestanden", none: "keine Angabe",
  not_checked: "nicht prüfbar", temperror: "nicht prüfbar (DNS)", permerror: "fehlerhafter Eintrag", neutral: "neutral",
};

function text(value: unknown): string {
  if (value === null || value === undefined || value === "") return "nicht prüfbar";
  if (typeof value === "string" && RESULT_LABEL[value]) return RESULT_LABEL[value];
  if (typeof value === "boolean") return value ? "ja" : "nein";
  return String(value);
}

/** Ergebnis aus Authentication-Results lesbar: „mx.example: DKIM bestanden, SPF …, DMARC …“. */
function reportedText(r: Record<string, unknown>): string {
  const parts = (["dkim", "spf", "dmarc"] as const).filter((k) => r[k] !== undefined && r[k] !== null)
    .map((k) => `${k.toUpperCase()} ${text(r[k])}`);
  return `${r.authserv_id ? `${String(r.authserv_id)}: ` : ""}${parts.join(", ") || "keine Ergebnisse"}`;
}

/** Aufklappbares Detail: Gründe und rohe Ergebnisse der eigenen Prüfungen. */
export function TrustPanel({ trust }: { trust: TrustReport | undefined }) {
  if (!trust) return null;
  const c = trust.checks ?? {};
  const plus = trust.reasons.filter((r) => r.weight > 0);
  const minus = trust.reasons.filter((r) => r.weight <= 0);
  const dkim = (c.dkim?.signatures ?? []) as { domain?: string; result?: string; aligned?: boolean }[];
  return (
    <details className="card stack" data-testid="trust-panel">
      <summary style={{ cursor: "pointer" }}>
        <b>Absender-Vertrauen</b> <TrustBadge trust={trust} /> <span className="small muted">{trust.score} von 100</span>
      </summary>
      {minus.length > 0 && <div><b className="small">Spricht dagegen</b><ul className="small">{minus.map((r) => <li key={r.code}>{r.text}</li>)}</ul></div>}
      {plus.length > 0 && <div><b className="small">Spricht dafür</b><ul className="small">{plus.map((r) => <li key={r.code}>{r.text}</li>)}</ul></div>}
      <dl className="kv small">
        <Row label="Domain">{trust.from_domain}</Row>
        <Row label={<Term name="DKIM" />}>{dkim.length ? dkim.map((s) => `${s.result ?? "?"} (d=${s.domain ?? "?"}${s.aligned ? ", passend" : ""})`).join("; ") : "keine Signatur"}</Row>
        <Row label={<Term name="SPF" />}>{text(c.spf?.result)}{c.spf?.source ? " (vom Mailserver gemeldet)" : " (beim nachträglichen Lesen nicht verlässlich prüfbar)"}</Row>
        <Row label={<Term name="DMARC" />}>{text(c.dmarc?.result)}{c.dmarc?.policy ? `, Richtlinie ${c.dmarc.policy}` : ""}</Row>
        <Row label={<Term name="Authentication-Results" label="Mailserver meldet" />}>{c.reported
          ? reportedText(c.reported as Record<string, unknown>)
          : c.reported_untrusted?.length
            ? `nicht gewertet (Kennung ${c.reported_untrusted.join(", ")} nicht als vertrauenswürdig eingetragen)`
            : "–"}</Row>
        <Row label={<Term name="BIMI" />}>{text(c.posture?.bimi)}</Row>
        <Row label="MTA-STS / TLS-RPT">{text(c.posture?.mta_sts)} / {text(c.posture?.tls_rpt)}</Row>
        <Row label="DNSSEC">{text(c.posture?.dnssec)}</Row>
        <Row label={<Term name="S/MIME" />}>{c.smime?.signed ? `${c.smime.kind === "pgp" ? "PGP-signiert (nicht geprüft)" : c.smime.valid ? "gültig" : "ungültig"}${c.smime.chain_trusted ? ", Kette vertrauenswürdig" : ""}${c.smime.signer_org ? `, ${c.smime.signer_org}` : ""}` : "nicht signiert"}</Row>
        <Row label={<Term name="TLS" label="Transport (TLS)" />}>{c.tls?.weakest ? (c.tls.weakest === "none" ? "unverschlüsselt" : c.tls.weakest) : "unbekannt"}</Row>
      </dl>
    </details>
  );
}

/** Was die Bereinigung entfernt hat (nur Zählwerte). */
export function SanitizeNote({ security }: { security?: JobSecurity }) {
  const removed = security?.sanitize ?? {};
  const labels: Record<string, string> = {
    hidden_element: "versteckte HTML-Elemente", html_comment: "HTML-Kommentare", script_style: "Skripte/Stile",
    zero_width: "unsichtbare Zeichen", bidi_control: "Richtungszeichen", tag_characters: "Tag-Zeichen",
    hidden_instructions: "versteckte Anweisungen",
  };
  const items = Object.entries(removed).filter(([k, v]) => v && labels[k]);
  if (!items.length) return null;
  return <p className="small muted">Vor dem Sprachmodell entfernt: {items.map(([k, v]) => `${labels[k]} (${v})`).join(", ")}.</p>;
}

/** Erklärung, wenn eine ausgehende Mail gesperrt wurde (Datenabfluss-Sperre im Backend). Sonst der normale Fehler. */
export function OutgoingError({ failure, error }: { failure: unknown; error: string | null }) {
  if (!(failure instanceof ApiError) || failure.code !== "dlp_blocked") return <Alert>{error}</Alert>;
  const violations = ((failure.detail as { violations?: { code: string; item: string; message: string }[] }).violations) ?? [];
  return (
    <Alert>
      <b>Nicht gesendet: Die Antwort enthält Angaben, die nicht aus dieser Mail stammen.</b>
      <div className="small">Das schützt davor, dass Daten anderer Kunden oder Links von Angreifern hinausgehen.
        Bitte den Text anpassen; erlaubte Links legt ein Admin in den Einstellungen fest.</div>
      <ul className="small" aria-label="Gesperrte Angaben">{violations.map((v, i) => <li key={i}>{v.message}</li>)}</ul>
    </Alert>
  );
}

/** Kennzeichnung eines Entwurfs aus dem Sprachmodell, bis ein Mensch ihn bearbeitet oder freigibt (Art. 50 KI-Verordnung). */
export function AiDraftBadge({ generatedBy, edited, sent }: { generatedBy: string; edited: boolean; sent: boolean }) {
  if (generatedBy === "vorlage" || edited || sent) return null;
  return (
    <span className="badge te" title={`Vom Sprachmodell (${generatedBy}) vorgeschlagen. Bitte prüfen; beim Versand wird die Mail maschinenlesbar als KI-unterstützt gekennzeichnet.`}>
      KI-Entwurf
    </span>
  );
}
