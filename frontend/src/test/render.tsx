import { render } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { expect } from "vitest";
import App from "../App";
import type { Me } from "../api";
import { mockApi, type Routes } from "./api-mock";
import { baseRoutes, fx } from "./fixtures";

/** Rendert die ganze App unter `path` mit nachgebildeter API. */
export function renderApp(path: string, { me = fx.meAdmin(), routes = {} }: { me?: Me | null; routes?: Routes } = {}) {
  window.history.pushState({}, "", path);
  const fetchMock = mockApi({ ...baseRoutes(me), ...routes });
  const user = userEvent.setup();
  return { ...render(<App />), user, fetchMock };
}

/**
 * Prüft mit axe-core auf Verstöße gegen WCAG 2.1 A/AA. Farbkontraste kann jsdom nicht berechnen,
 * die prüft die Stilvorlage (siehe Kommentar zu --faint in index.css).
 */
export async function expectNoA11yViolations(container: Element = document.body) {
  const result = await axe.run(container, {
    runOnly: { type: "tag", values: ["wcag2a", "wcag2aa", "wcag21a", "wcag21aa"] },
    rules: { "color-contrast": { enabled: false } },
  });
  const messages = result.violations.map((v) => `${v.id}: ${v.help} (${v.nodes.map((n) => n.target.join(" ")).join(", ")})`);
  expect(messages).toEqual([]);
}
