import { expect, test, type Page } from "@playwright/test";

// Bildschirmfotos der Sicherheitsfunktionen mit den Demo-Daten aus scripts/seed_security_demo.py:
//   SCREENSHOTS_DIR=/pfad npx playwright test screens-security --project=desktop
// Desktop 1440×900, einige zusätzlich mobil (390×844). Ändert keine Daten.
const DIR = process.env.SCREENSHOTS_DIR;
test.skip(!DIR, "nur mit SCREENSHOTS_DIR");
test.beforeEach(({}, info) => { test.skip(info.project.name !== "desktop", "Größen stellt der Test selbst ein"); });
test.use({ viewport: { width: 1440, height: 900 } });

const ADMIN = { email: "demo@inbound.local", password: process.env.E2E_ADMIN_PASSWORD ?? "e2e-admin-passwort" };

async function settle(page: Page) {
  await page.waitForLoadState("networkidle");
  // Keine Ladeplatzhalter mehr im Bild
  await expect(page.locator('[aria-busy="true"]')).toHaveCount(0);
}

// Ausschnitt in Fenstergröße (die Seitenleiste bleibt wie im Browser stehen)
async function shot(page: Page, name: string, focus?: string) {
  await settle(page);
  if (focus) await page.locator(focus).first().evaluate((el) => el.scrollIntoView({ block: "start" }));
  await page.screenshot({ path: `${DIR}/${name}.png`, animations: "disabled" });
}

async function login(page: Page) {
  await page.goto("/");
  await page.getByLabel("E-Mail").fill(ADMIN.email);
  await page.getByLabel("Passwort").fill(ADMIN.password);
  await page.getByRole("button", { name: "Anmelden" }).click();
  await expect(page.getByRole("navigation", { name: "Hauptnavigation" })).toBeAttached();
}

async function openJob(page: Page, summary: RegExp, view = "all") {
  await page.goto(`/inbox?view=${view}`);
  await page.getByRole("link", { name: summary }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
  await settle(page);
}

async function openTrust(page: Page) {
  const panel = page.getByTestId("trust-panel");
  if (!(await panel.evaluate((el) => (el as HTMLDetailsElement).open))) await panel.locator("summary").click();
  return panel;
}

test("Sicherheit: Desktop", async ({ page }) => {
  await page.goto("/login?fehler=google");
  await expect(page.getByText(/Anmeldung mit Google ist für Inbound Lab nicht möglich/)).toBeVisible();
  await shot(page, "10-anmeldung-google-abgelehnt");

  await login(page);
  await expect(page.getByRole("heading", { name: "So laufen die Anwendungsfälle" })).toBeVisible();
  await shot(page, "01-uebersicht");

  await openJob(page, /Rechnung Dezember/);
  await shot(page, "02a-vorgang-rechnung");
  await openTrust(page);
  await shot(page, "02b-rechnung-absender-pruefung", '[data-testid="trust-panel"]');

  await openJob(page, /Kaffeemaschine/, "review");
  await shot(page, "03-vorgang-quarantaene");

  await openJob(page, /Neue Bankverbindung/, "review");
  await shot(page, "04a-vorgang-bankdaten-gefaelscht");
  await openTrust(page);
  await shot(page, "04b-bankdaten-absender-pruefung", '[data-testid="trust-panel"]');

  await page.goto("/inbox?view=spam");
  await shot(page, "05-posteingang-spam");

  await openJob(page, /Kanzlei Hansen/);
  const panel = await openTrust(page);
  await panel.evaluate((el) => el.scrollIntoView({ block: "start" }));
  await panel.getByRole("button", { name: "Was heißt S/MIME?" }).click();
  await expect(page.getByRole("dialog", { name: "Was heißt S/MIME?" })).toBeVisible();
  await shot(page, "06-vorgang-smime-vertrauenswuerdig");
  await page.keyboard.press("Escape");

  await page.getByRole("button", { name: "Antwort entwerfen" }).click();
  await expect(page.getByRole("dialog", { name: "Antwort an den Absender" }).getByText("KI-Entwurf")).toBeVisible();
  await shot(page, "07-antwortentwurf-ki");
  await page.keyboard.press("Escape");

  await page.goto("/mailboxes");
  await expect(page.getByText("nur TLS 1.3")).toBeVisible();
  await shot(page, "08-postfaecher-tls");

  await page.goto("/settings");
  await expect(page.getByRole("heading", { name: "Ort der Verarbeitung und KI-Kennzeichnung" })).toBeVisible();
  await shot(page, "09-einstellungen");

  await page.goto("/inbox");
  await shot(page, "11-posteingang-pruefen");

  await page.getByRole("button", { name: /^Konto von/ }).click();
  await expect(page.getByRole("menu", { name: "Konto" })).toBeVisible();
  await shot(page, "12-kontomenue");
});

test("Sicherheit: mobil", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await page.goto("/login?fehler=google");
  await expect(page.getByText(/Anmeldung mit Google ist für Inbound Lab nicht möglich/)).toBeVisible();
  await shot(page, "m03-anmeldung-google-mobil");
  await login(page);
  await expect(page.getByRole("heading", { name: "So laufen die Anwendungsfälle" })).toBeVisible();
  await shot(page, "m01-uebersicht-mobil");
  await openJob(page, /Neue Bankverbindung/, "review");
  await shot(page, "m02-vorgang-bankdaten-mobil");
});

test("Zielsysteme: Vorlagen", async ({ page }) => {
  await login(page);
  await page.goto("/connectors");
  await page.getByRole("button", { name: "Aus Vorlage anlegen" }).click();
  const picker = page.getByRole("dialog", { name: "Aus Vorlage anlegen" });
  await expect(picker.getByRole("list", { name: "Vorlagen" })).toBeVisible();
  await shot(page, "13-zielsysteme-vorlagen");
  await picker.getByRole("button", { name: /Lexware Office/ }).click();
  await expect(page.getByRole("dialog", { name: "Lexware Office einrichten" })).toBeVisible();
  await shot(page, "13b-zielsysteme-vorlage-lexware");
});
