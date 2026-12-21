import { defineConfig } from "vite";
import react from "@vitejs/plugin-react-swc";

// Das Zielsystem wird unter <BASE_PATH>ziel/ ausgeliefert, im selben Container wie der Admin.
// Seine Daten holt es über das Backend (<BASE_PATH>api/demo-target), nie direkt vom ticket_service.
const env = (globalThis as any).process?.env ?? {};
const raw = String(env.BASE_PATH ?? "/").trim() || "/";
const appBase = `/${raw.replace(/^\/+|\/+$/g, "")}/`.replace(/^\/\/$/, "/");
const backend: string = env.VITE_BACKEND_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  base: `${appBase}ziel/`,
  plugins: [react()],
  build: { assetsInlineLimit: 0 },
  server: {
    port: 5174,
    proxy: {
      [`${appBase}api/`]: {
        target: backend,
        changeOrigin: true,
        rewrite: (path: string) => path.slice(`${appBase}api`.length),
      },
    },
  },
});
