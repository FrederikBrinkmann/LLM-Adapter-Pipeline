import react from "@vitejs/plugin-react-swc";
import { defineConfig } from "vitest/config";

// Komponententests: jsdom, kein Netz. Die API wird auf Ebene von fetch nachgebildet (src/test/api-mock.ts),
// mit Antworten aus src/test/contract.json, die der Backend-Test tests/test_ui_contract.py aus der echten API erzeugt.
export default defineConfig({
  plugins: [react()],
  test: {
    environment: "jsdom",
    setupFiles: ["./src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
    restoreMocks: true,
    testTimeout: 15_000,
  },
});
