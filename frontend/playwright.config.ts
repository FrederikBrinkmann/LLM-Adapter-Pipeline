import { defineConfig, devices } from "@playwright/test";

// Rauchtests im Browser gegen Backend (SQLite, Passwort-Anmeldung, Mock-Modell) und Vite-Dev-Server.
// Start: npm run e2e (beim ersten Mal: npx playwright install chromium).
// Python mit den Backend-Abhängigkeiten: E2E_PYTHON=/pfad/zu/python, sonst .venv im Repo.
const apiPort = Number(process.env.E2E_API_PORT ?? 8010);
const uiPort = Number(process.env.E2E_UI_PORT ?? 5180);

export default defineConfig({
  testDir: "./e2e",
  fullyParallel: false,
  workers: 1,
  retries: process.env.CI ? 1 : 0,
  reporter: process.env.CI ? "github" : "list",
  use: {
    baseURL: `http://127.0.0.1:${uiPort}`,
    locale: "de-DE",
    trace: "retain-on-failure",
  },
  projects: [
    { name: "desktop", use: { ...devices["Desktop Chrome"] } },
    { name: "tablet", use: { ...devices["Desktop Chrome"], viewport: { width: 820, height: 1180 } } },
  ],
  webServer: [
    {
      command: "bash e2e/backend.sh",
      url: `http://127.0.0.1:${apiPort}/health`,
      env: { E2E_API_PORT: String(apiPort), E2E_UI_PORT: String(uiPort) },
      reuseExistingServer: false,
      timeout: 120_000,
    },
    {
      command: `npx vite --port ${uiPort} --strictPort --host 127.0.0.1`,
      url: `http://127.0.0.1:${uiPort}`,
      env: { VITE_BACKEND_URL: `http://127.0.0.1:${apiPort}` },
      reuseExistingServer: false,
      timeout: 60_000,
    },
  ],
});
