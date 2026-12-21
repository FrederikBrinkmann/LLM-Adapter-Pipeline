import { defineConfig, type Plugin } from "vite";
import react from "@vitejs/plugin-react-swc";

// Öffentlicher Pfad der App, z. B. "/inbound/app/" hinter dem Reverse-Proxy von raum5.tech.
// Er steuert die Adressen der Dateien, den Router und die API-Adresse (import.meta.env.BASE_URL).
function normalizeBase(value: string | undefined): string {
  const raw = (value ?? "/").trim() || "/";
  return `/${raw.replace(/^\/+|\/+$/g, "")}/`.replace(/^\/\/$/, "/");
}

const base = normalizeBase(process.env.BASE_PATH);

// /api wird im Entwicklungsserver an das Backend weitergereicht, im Container übernimmt das nginx.
const backend = process.env.VITE_BACKEND_URL ?? "http://127.0.0.1:8000";
// Das Demo-Zielsystem (ticket_frontend) läuft in der Entwicklung als eigener Vite-Server.
const demoTarget = process.env.VITE_DEMO_TARGET_DEV_URL ?? "http://127.0.0.1:5174";

/** Rechtstexte liegen als statische Seiten in public/; nginx liefert sie unter /datenschutz und /agb aus. */
function legalPages(): Plugin {
  const pages: Record<string, string> = { datenschutz: "datenschutz.html", agb: "agb.html" };
  return {
    name: "legal-pages",
    configureServer(server) {
      server.middlewares.use((req, _res, next) => {
        const path = (req.url ?? "").split("?")[0];
        for (const [name, file] of Object.entries(pages)) {
          if (path === `${base}${name}`) req.url = `${base}${file}`;
        }
        next();
      });
    },
  };
}

export default defineConfig({
  base,
  plugins: [react(), legalPages()],
  build: { assetsInlineLimit: 0 },
  server: {
    port: 5173,
    proxy: {
      // Mit Schrägstrich, sonst landet auch die Seite /api-keys beim Backend
      [`${base}api/`]: { target: backend, changeOrigin: true, rewrite: (path) => path.slice(`${base}api`.length) },
      [`${base}ziel/`]: { target: demoTarget, changeOrigin: true },
    },
  },
});
