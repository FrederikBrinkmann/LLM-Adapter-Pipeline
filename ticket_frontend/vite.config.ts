import { defineConfig } from "vite";
import react from "@vitejs/plugin-react-swc";

const target: string =
  (globalThis as any).process?.env?.VITE_TARGET_URL ?? "http://127.0.0.1:9000";

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5174,
    proxy: {
      "/api": {
        target,
        changeOrigin: true,
        rewrite: (path: string) => path.replace(/^\/api/, ""),
      },
    },
  },
});
