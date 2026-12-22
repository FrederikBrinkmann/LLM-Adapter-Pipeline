import "@testing-library/jest-dom/vitest";
import { cleanup } from "@testing-library/react";
import { afterEach, beforeEach } from "vitest";
import { assertAllHandled, resetApiMock } from "./api-mock";

// jsdom kennt kein Layout
Element.prototype.scrollIntoView ??= function scrollIntoView() {};
window.scrollTo = () => undefined;

beforeEach(() => {
  localStorage.clear();
  sessionStorage.clear();
  window.history.replaceState({}, "", "/");
});

afterEach(() => {
  cleanup();
  // Jede Anfrage, für die ein Test keine Antwort vorgesehen hat, lässt ihn scheitern
  assertAllHandled();
  resetApiMock();
});
