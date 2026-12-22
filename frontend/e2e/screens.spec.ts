import { expect, test, type Page } from "@playwright/test";

// Bildschirmfotos der wichtigsten Seiten für Reviews: SCREENSHOTS_DIR=/pfad npm run e2e -- screens
const DIR = process.env.SCREENSHOTS_DIR;
test.skip(!DIR, "nur mit SCREENSHOTS_DIR");

const ADMIN = { email: "demo@inbound.local", password: process.env.E2E_ADMIN_PASSWORD ?? "e2e-admin-passwort" };

async function shot(page: Page, name: string) {
  await page.waitForLoadState("networkidle");
  await page.screenshot({ path: `${DIR}/${test.info().project.name}-${name}.png`, fullPage: true });
}

test("Hauptseiten", async ({ page }) => {
  await page.goto("/");
  await shot(page, "01-anmeldung");
  await page.getByLabel("E-Mail").fill(ADMIN.email);
  await page.getByLabel("Passwort").fill(ADMIN.password);
  await page.getByRole("button", { name: "Anmelden" }).click();
  await expect(page.getByRole("heading", { name: "So laufen die Anwendungsfälle" })).toBeVisible();
  await shot(page, "02-uebersicht");

  for (const [path, name] of [
    ["/inbox", "03-posteingang"], ["/usecases", "04-anwendungsfaelle"], ["/mailboxes", "06-postfaecher"],
    ["/members", "07-mitglieder"], ["/audit", "09-protokoll"], ["/settings", "10-einstellungen"],
  ] as const) {
    await page.goto(path);
    await shot(page, name);
  }

  // Editor: neue Version speichern, dann Auswertung und Versionsvergleich
  await page.goto("/usecases/1");
  await page.getByRole("navigation", { name: "Abschnitte" }).getByRole("button", { name: "Allgemein" }).click();
  await page.getByLabel("Hinweise").fill(`Schadennummern beginnen mit S- (${test.info().project.name}).`);
  await page.getByLabel("Notiz zur Änderung").fill("Hinweis zu Schadennummern");
  await page.getByRole("button", { name: "Speichern" }).click();
  await expect(page.getByText(/Gespeichert als Version/)).toBeVisible();
  await page.getByRole("navigation", { name: "Abschnitte" }).getByRole("button", { name: "Auswertung" }).click();
  await shot(page, "05a-editor-auswertung");
  await page.getByRole("navigation", { name: "Abschnitte" }).getByRole("button", { name: "Versionen" }).click();
  await page.getByRole("button", { name: /vergleichen/ }).first().click();
  await expect(page.getByText(/Zeile.* hinzugefügt/)).toBeVisible();
  await shot(page, "05b-versionen-vergleichen");

  await page.goto("/api-keys");
  await page.getByRole("button", { name: "Neuer API-Key" }).first().click();
  await page.getByRole("dialog").getByRole("button", { name: "Key erzeugen" }).click();
  await expect(page.getByText("Bitte gib dem Key einen Namen")).toBeVisible();
  await shot(page, "08a-api-key-pruefung");
  const keyName = `Mailserver ${test.info().project.name}`;
  await page.getByRole("dialog").getByLabel("Name").fill(keyName);
  await page.getByRole("dialog").getByRole("button", { name: "Key erzeugen" }).click();
  await expect(page.getByTestId("api-key-secret")).toBeVisible();
  // Der echte Key gehört nicht ins Bild
  await page.getByTestId("api-key-secret").evaluate((el) => { el.textContent = "ilab_xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx"; });
  await shot(page, "08b-api-key-einmalig");
  await page.getByRole("checkbox", { name: "Ich habe den Key sicher gespeichert." }).check();
  await page.getByRole("button", { name: "Fertig" }).click();
  await page.getByRole("button", { name: `API-Key „${keyName}“ widerrufen` }).click();
  await shot(page, "08c-widerrufen-bestaetigen");
});
