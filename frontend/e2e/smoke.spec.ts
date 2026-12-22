import { expect, test, type Page } from "@playwright/test";

// Zugangsdaten der Wegwerf-Datenbank aus e2e/backend.sh
const ADMIN = { email: "demo@inbound.local", password: process.env.E2E_ADMIN_PASSWORD ?? "e2e-admin-passwort" };

async function login(page: Page) {
  await page.goto("/");
  await page.getByLabel("E-Mail").fill(ADMIN.email);
  await page.getByLabel("Passwort").fill(ADMIN.password);
  await page.getByRole("button", { name: "Anmelden" }).click();
  await expect(page.getByRole("navigation", { name: "Hauptnavigation" })).toBeVisible();
}

async function openNav(page: Page) {
  // Auf Tablet-Breite liegt die Navigation hinter „Menü“
  const menu = page.getByRole("button", { name: "Menü" });
  if (await menu.isVisible()) await menu.click();
}

test("Anmelden mit Passwort (Entwicklung) und Übersicht", async ({ page }) => {
  await login(page);
  await expect(page.getByRole("heading", { level: 1, name: "Demo GmbH" })).toBeVisible();
  await expect(page.getByRole("heading", { name: "So laufen die Anwendungsfälle" })).toBeVisible();
  await expect(page).toHaveTitle(/Inbound Lab/);
});

test("Navigation enthält Einrichten mit Postfächern und Verwaltung", async ({ page }) => {
  await login(page);
  await openNav(page);
  const nav = page.getByRole("navigation", { name: "Hauptnavigation" });
  await expect(nav.getByRole("group", { name: "Einrichten" }).getByRole("link", { name: "Postfächer" })).toBeVisible();
  await nav.getByRole("link", { name: "Protokoll" }).click();
  await expect(page.getByRole("heading", { level: 1, name: "Protokoll" })).toBeVisible();
});

test("Anwendungsfall anlegen", async ({ page }) => {
  await login(page);
  await openNav(page);
  await page.getByRole("navigation", { name: "Hauptnavigation" }).getByRole("link", { name: "Anwendungsfälle" }).click();
  await page.getByRole("button", { name: "Neuer Anwendungsfall" }).click();
  const dialog = page.getByRole("dialog", { name: "Neuer Anwendungsfall" });
  await dialog.getByRole("button", { name: "Anlegen" }).click();
  await expect(dialog.getByText("Bitte einen Namen eingeben.")).toBeVisible();
  const name = `Rechnungseingang ${test.info().project.name} ${Date.now()}`;
  await dialog.getByLabel("Name").fill(name);
  await dialog.getByRole("button", { name: "Anlegen" }).click();
  await expect(page.getByRole("heading", { level: 1, name })).toBeVisible();
  await expect(page.getByText("Alles gespeichert")).toBeVisible();
});
