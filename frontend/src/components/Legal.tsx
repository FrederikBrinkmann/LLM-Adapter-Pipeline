import { appUrl } from "../api";

export const IMPRESSUM_URL = "https://raum5.tech/impressum";
export const RAUM5_PRIVACY_URL = "https://raum5.tech/datenschutz";

/** Dauerhafter Hinweis: Das ist ein Prototyp. */
export function ProtoHint() {
  return (
    <div className="proto-hint" role="note">
      <b>Prototyp</b>
      <span>Prototyp – bitte keine echten personenbezogenen Daten eingeben.</span>
    </div>
  );
}

/** Fußzeile mit Rechtstexten. Die Seiten sind statisch und ohne Anmeldung erreichbar. */
export function LegalFooter() {
  return (
    <footer className="legal-foot">
      <span className="grow">Inbound Lab · ein Prototyp von RAUM5</span>
      <a href={appUrl("datenschutz")}>Datenschutzhinweise</a>
      <a href={appUrl("agb")}>Nutzungsbedingungen</a>
      <a href={IMPRESSUM_URL} rel="noopener">Impressum</a>
      <a href={RAUM5_PRIVACY_URL} rel="noopener">Datenschutz raum5.tech</a>
    </footer>
  );
}
