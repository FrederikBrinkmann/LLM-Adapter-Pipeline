import { defineConfig } from "vite";
import react from "@vitejs/plugin-react-swc";

// /api wird im Entwicklungsserver an das Backend weitergereicht, im Container übernimmt das nginx.
const backend = process.env.VITE_BACKEND_URL ?? "http://127.0.0.1:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: {
      // Mit Schrägstrich, sonst landet auch die Seite /api-keys beim Backend
      "/api/": { target: backend, changeOrigin: true, rewrite: (path) => path.replace(/^\/api\//, "/") },
    },
  },
});
