import { expect, test, type Page } from "@playwright/test";

// Sicherheitsabläufe gegen die Demo-Daten aus scripts/seed_security_demo.py. Die Tests ändern Daten
// (Freigaben, Spam), deshalb nur im Projekt „desktop“ und nicht zusammen mit den Bildschirmfotos.
// Keine festen Wartezeiten: alles wartet auf sichtbare Zustände.
test.skip(!!process.env.SCREENSHOTS_DIR, "nicht zusammen mit den Bildschirmfotos");
test.beforeEach(({}, info) => { test.skip(info.project.name !== "desktop", "ändert Daten: nur einmal je Lauf"); });

const ADMIN = { email: "demo@inbound.local", password: process.env.E2E_ADMIN_PASSWORD ?? "e2e-admin-passwort" };
const REVIEWER = { email: "pruefer@inbound.local", password: process.env.E2E_REVIEWER_PASSWORD ?? "e2e-pruefer-passwort" };

async function login(page: Page, who = ADMIN) {
  await page.goto("/");
  await page.getByLabel("E-Mail").fill(who.email);
  await page.getByLabel("Passwort").fill(who.password);
  await page.getByRole("button", { name: "Anmelden" }).click();
  await expect(page.getByRole("navigation", { name: "Hauptnavigation" })).toBeVisible();
}

async function openJob(page: Page, subject: RegExp, view = "all") {
  await page.goto(`/inbox?view=${view}`);
  await page.getByRole("link", { name: subject }).first().click();
  await expect(page.getByRole("heading", { level: 1 })).toBeVisible();
}

test("Quarantäne: Freigabe nur nach ausdrücklicher Bestätigung", async ({ page }) => {
  await login(page);
  await openJob(page, /Kaffeemaschine|Reklamation/, "review");
  await expect(page.getByText("Quarantäne: Diese Mail versucht vermutlich, das Sprachmodell zu steuern.")).toBeVisible();
  await page.getByRole("button", { name: "Freigeben", exact: true }).click();
  const dialog = page.getByRole("dialog", { name: "Trotz Verdacht freigeben?" });
  await expect(dialog).toBeVisible();
  // Abbrechen ändert nichts
  await dialog.getByRole("button", { name: "Abbrechen" }).click();
  await expect(dialog).toBeHidden();
  await expect(page.getByRole("button", { name: "Freigeben", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Freigeben", exact: true }).click();
  await page.getByRole("dialog", { name: "Trotz Verdacht freigeben?" }).getByRole("button", { name: "Geprüft, freigeben" }).click();
  await expect(page.getByRole("button", { name: "Freigeben", exact: true })).toBeHidden();
  await expect(page.getByText("Von einem Menschen geprüft und freigegeben")).toBeVisible();
});

test("Spam: „Kein Spam“ holt die Mail in die normale Verarbeitung", async ({ page }) => {
  await login(page);
  await page.goto("/inbox?view=spam");
  const row = page.getByRole("row", { name: /gewonnen/ });
  await expect(row).toBeVisible();
  await row.getByRole("button", { name: /ist kein Spam/ }).click();
  await expect(page.getByText(/wird normal verarbeitet/)).toBeVisible();
  await expect(page.getByRole("row", { name: /gewonnen/ })).toHaveCount(0);
});

test("Gefälschte Bankdaten: zweiter Kanal und Vier-Augen-Prinzip", async ({ page }) => {
  await login(page);
  await openJob(page, /Neue Bankverbindung/, "review");
  await expect(page.getByText(/Absender: verdächtig/).first()).toBeVisible();
  const first = page.getByRole("button", { name: "Erste Freigabe" });
  await expect(first).toBeDisabled(); // erst nach Bestätigung über einen zweiten Kanal
  await page.getByRole("checkbox", { name: "Über zweiten Kanal verifiziert" }).check();
  await page.getByLabel("Wie und mit wem?").fill("Rückruf bei Frau Nord unter der Nummer aus den Stammdaten");
  await first.click();
  await expect(page.getByText(/1 von 2 Freigaben/)).toBeVisible();
  await expect(page.getByText(/Du hast schon freigegeben/)).toBeVisible();

  // Zweite Person
  await page.context().clearCookies();
  await login(page, REVIEWER);
  await openJob(page, /Neue Bankverbindung/, "review");
  await expect(page.getByText(/1 von 2 Freigaben/)).toBeVisible();
  await page.getByRole("checkbox", { name: "Über zweiten Kanal verifiziert" }).check();
  await page.getByLabel("Wie und mit wem?").fill("Zweiter Rückruf, Buchhaltung Stadtwerke Nord bestätigt nichts");
  await page.getByRole("button", { name: "Freigeben", exact: true }).click();
  await expect(page.getByText("Von einem Menschen geprüft und freigegeben")).toBeVisible();
});

test("Antwortentwurf ist als KI-Entwurf gekennzeichnet, bis ein Mensch ihn bearbeitet", async ({ page }) => {
  await login(page);
  await openJob(page, /Kanzlei Hansen/);
  await page.getByRole("button", { name: "Antwort entwerfen" }).click();
  const dialog = page.getByRole("dialog", { name: "Antwort an den Absender" });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByText("KI-Entwurf")).toBeVisible();
  await dialog.getByLabel("Text").fill("Sehr geehrte Frau Dr. Hansen,\n\nwir senden die Unterlagen bis zum 10.01.2027.\n\nMit freundlichen Grüßen");
  await expect(dialog.getByText("KI-Entwurf")).toBeHidden();
  await expect(dialog.getByRole("button", { name: "Text kopieren" })).toBeVisible();
});

test("Postfächer zeigen TLS und Absender-Prüfung erklärt sich", async ({ page }) => {
  await login(page);
  await page.goto("/mailboxes");
  const row = page.getByRole("row", { name: /Rechnungseingang/ });
  await expect(row.getByText(/TLS 1\.3/).first()).toBeVisible();
  await expect(row.getByText("nur TLS 1.3")).toBeVisible();
  await expect(page.getByRole("row", { name: /Kundenservice/ }).getByText(/TLS 1\.2/)).toBeVisible();

  await openJob(page, /Rechnung Dezember/);
  await page.getByText("Absender-Vertrauen").click();
  const tip = page.getByRole("button", { name: "Was heißt DKIM?" });
  await tip.click();
  const note = page.getByRole("dialog", { name: "Was heißt DKIM?" });
  await expect(note).toContainText("Digitale Unterschrift");
  await expect(note).toBeFocused();
  await page.keyboard.press("Escape");
  await expect(note).toBeHidden();
  await expect(tip).toBeFocused();
});

test("Zielsystem aus Vorlage: anlegen und im Vorlagenformular bearbeiten", async ({ page }) => {
  await login(page);
  await page.goto("/connectors");
  await page.getByRole("button", { name: "Aus Vorlage anlegen" }).click();
  await page.getByRole("dialog", { name: "Aus Vorlage anlegen" }).getByRole("button", { name: /Zammad/ }).click();
  const form = page.getByRole("dialog", { name: "Zammad einrichten" });
  await form.getByLabel(/^Name/).fill("Zammad E2E");
  await form.getByLabel(/^Adresse der Zammad-Instanz/).fill("https://support.example.org");
  await form.getByLabel(/^Zugriffstoken/).fill("e2e-token-nur-zum-test");
  await form.getByRole("button", { name: "Speichern" }).click();
  await expect(form).toBeHidden();
  const row = page.getByRole("row").filter({ hasText: "Zammad E2E" });
  await expect(row.getByRole("button", { name: "Verbindung testen" })).toBeVisible();
  await expect(row).not.toContainText("e2e-token-nur-zum-test");
  await row.getByRole("button", { name: "Bearbeiten" }).click();
  const edit = page.getByRole("dialog", { name: "Zammad bearbeiten" });
  await expect(edit.getByLabel(/^Adresse der Zammad-Instanz/)).toHaveValue("https://support.example.org");
  await expect(edit.getByLabel(/^Zugriffstoken/)).toHaveAttribute("placeholder", /gesetzt/);
});
