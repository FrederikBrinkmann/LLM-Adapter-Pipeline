import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";
import { validateKeyName } from "./ApiKeys";

function routes(overrides = {}) {
  let keys = fx.apiKeys();
  const created = fx.createdApiKey();
  return {
    "GET /api-keys": () => keys,
    "POST /api-keys": () => { keys = [{ ...created, key: undefined } as never, ...keys]; return created; },
    "DELETE /api-keys/:id": ({ params }: { params: Record<string, string> }) => {
      keys = keys.map((k) => (String(k.id) === params.id ? { ...k, revoked_at: "2026-12-21T10:00:00+00:00" } : k));
      return keys.find((k) => String(k.id) === params.id);
    },
    "GET /usecases": fx.useCases(),
    ...overrides,
  };
}

describe("API-Keys", () => {
  it("listet Keys nur mit Präfix und Status", async () => {
    renderApp("/api-keys", { routes: routes() });
    const table = await screen.findByRole("table");
    const [active, revoked] = fx.apiKeys().sort((a) => (a.revoked_at ? 1 : -1));
    expect(within(table).getByText(`${active.prefix}…`)).toBeInTheDocument();
    expect(within(table).getByText("widerrufen")).toBeInTheDocument();
    expect(within(table).queryByRole("button", { name: `API-Key „${revoked.name}“ widerrufen` })).not.toBeInTheDocument();
    expect(document.body).not.toHaveTextContent(fx.createdApiKey().key);
  });

  it("zeigt einen leeren Zustand mit nächstem Schritt", async () => {
    renderApp("/api-keys", { routes: routes({ "GET /api-keys": [] }) });
    expect(await screen.findByText("Noch kein API-Key")).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Ersten API-Key anlegen" })).toBeInTheDocument();
  });

  it("prüft den Namen mit deutschen Meldungen", async () => {
    const { user } = renderApp("/api-keys", { routes: routes() });
    await user.click(await screen.findByRole("button", { name: "Neuer API-Key" }));
    const dialog = screen.getByRole("dialog", { name: "Neuer API-Key" });
    await user.click(within(dialog).getByRole("button", { name: "Key erzeugen" }));
    const input = within(dialog).getByRole("textbox", { name: "Name" });
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription(/Bitte gib dem Key einen Namen/);
    expect(requests("POST", "/api-keys")).toHaveLength(0);
    expect(validateKeyName("x")).toBe("Der Name braucht mindestens 2 Zeichen.");
    expect(validateKeyName("x".repeat(81))).toBe("Der Name darf höchstens 80 Zeichen haben.");
  });

  it("zeigt den neuen Key genau einmal, mit Kopieren und Rückfrage beim Schließen", async () => {
    const { user } = renderApp("/api-keys", { routes: routes() });
    const secret = fx.createdApiKey().key;
    await user.click(await screen.findByRole("button", { name: "Neuer API-Key" }));
    await user.type(screen.getByRole("textbox", { name: "Name" }), "Mailserver");
    await user.click(screen.getByRole("button", { name: "Key erzeugen" }));

    const dialog = await screen.findByRole("dialog", { name: "API-Key „Mailserver“ erzeugt" });
    expect(within(dialog).getByTestId("api-key-secret")).toHaveTextContent(secret);
    expect(requests("POST", "/api-keys")[0].body).toEqual({ name: "Mailserver" });
    // Beispiel nutzt den Pfad der App (BASE_PATH) und einen echten Anwendungsfall
    expect(within(dialog).getByText(/curl -X POST/)).toHaveTextContent(`${window.location.origin}/api/ingest`);
    expect(within(dialog).getByText(/curl -X POST/)).toHaveTextContent(`"use_case": "${fx.useCases().find((u) => u.active)!.slug}"`);

    await user.click(within(dialog).getByRole("button", { name: "Key kopieren" }));
    expect(await navigator.clipboard.readText()).toBe(secret);
    expect(within(dialog).getByRole("button", { name: "Kopiert" })).toBeInTheDocument();

    // Schließen ohne Bestätigung: Rückfrage, Abbrechen führt zurück zum Key
    expect(within(dialog).getByRole("button", { name: "Fertig" })).toBeDisabled();
    await user.keyboard("{Escape}");
    const ask = await screen.findByRole("dialog", { name: "Key wirklich nicht gespeichert?" });
    await user.click(within(ask).getByRole("button", { name: "Zurück zum Key" }));
    expect(screen.getByTestId("api-key-secret")).toBeInTheDocument();

    await user.click(within(dialog).getByRole("checkbox", { name: "Ich habe den Key sicher gespeichert." }));
    await user.click(within(dialog).getByRole("button", { name: "Fertig" }));
    await waitFor(() => expect(screen.queryByRole("dialog")).not.toBeInTheDocument());
    // Danach steht der Klartext nirgends mehr
    expect(document.body).not.toHaveTextContent(secret);
  });

  it("widerruft erst nach Bestätigung im Dialog", async () => {
    const { user } = renderApp("/api-keys", { routes: routes() });
    const active = fx.apiKeys().find((k) => !k.revoked_at)!;
    const button = await screen.findByRole("button", { name: `API-Key „${active.name}“ widerrufen` });

    await user.click(button);
    let ask = screen.getByRole("dialog", { name: "API-Key widerrufen?" });
    await user.click(within(ask).getByRole("button", { name: "Abbrechen" }));
    expect(requests("DELETE", `/api-keys/${active.id}`)).toHaveLength(0);
    expect(button).toHaveFocus();

    await user.click(button);
    ask = screen.getByRole("dialog", { name: "API-Key widerrufen?" });
    await user.click(within(ask).getByRole("button", { name: "Widerrufen" }));
    await waitFor(() => expect(requests("DELETE", `/api-keys/${active.id}`)).toHaveLength(1));
    expect(await screen.findByText(`API-Key „${active.name}“ widerrufen.`)).toBeInTheDocument();
    await waitFor(() => expect(screen.queryByRole("button", { name: `API-Key „${active.name}“ widerrufen` })).not.toBeInTheDocument());
  });

  it("hat keine erkennbaren Barrieren, auch im Dialog", async () => {
    const { user } = renderApp("/api-keys", { routes: routes() });
    await screen.findByRole("table");
    await expectNoA11yViolations();
    await user.click(screen.getByRole("button", { name: "Neuer API-Key" }));
    await expectNoA11yViolations();
  });
});
