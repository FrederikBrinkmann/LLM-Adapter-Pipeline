import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { fail, requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

const editorRoutes = {
  "GET /usecases/:id": fx.useCase(),
  "GET /connectors": fx.connectors(),
  "GET /models": fx.models(),
  "GET /mailboxes": [],
  "GET /usecases/:id/versions": fx.versions(),
};

describe("Anwendungsfälle", () => {
  it("listet Anwendungsfälle mit Status und Link zum Ausprobieren", async () => {
    renderApp("/usecases", { routes: { "GET /usecases": fx.useCases() } });
    const table = await screen.findByRole("table", { name: "Anwendungsfälle" });
    for (const u of fx.useCases()) {
      expect(within(table).getByRole("link", { name: u.name })).toHaveAttribute("href", `/usecases/${u.id}`);
      expect(within(table).getByRole("link", { name: `${u.name} ausprobieren` })).toHaveAttribute("href", `/playground?usecase=${u.id}`);
    }
  });

  it("führt im leeren Zustand zum Anlegen", async () => {
    const { user } = renderApp("/usecases", { routes: { "GET /usecases": [] } });
    await user.click(await screen.findByRole("button", { name: "Ersten Anwendungsfall anlegen" }));
    expect(screen.getByRole("dialog", { name: "Neuer Anwendungsfall" })).toBeInTheDocument();
  });

  it("prüft den Namen und legt aus einer Vorlage an", async () => {
    const template = fx.useCases()[0];
    const { user } = renderApp("/usecases", {
      routes: { "GET /usecases": fx.useCases(), "POST /usecases": { ...fx.useCase(), id: 42 }, ...editorRoutes },
    });
    await user.click(await screen.findByRole("button", { name: "Neuer Anwendungsfall" }));
    const dialog = screen.getByRole("dialog", { name: "Neuer Anwendungsfall" });
    await user.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(within(dialog).getByRole("textbox", { name: "Name" })).toHaveAccessibleDescription("Bitte einen Namen eingeben.");
    expect(requests("POST", "/usecases")).toHaveLength(0);

    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "Rechnungseingang");
    await user.selectOptions(within(dialog).getByRole("combobox", { name: "Vorlage" }), `Kopie von „${template.name}“`);
    await user.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    await waitFor(() => expect(requests("POST", "/usecases")).toHaveLength(1));
    expect(requests("POST", "/usecases")[0].body).toMatchObject({ name: "Rechnungseingang", config: fx.useCase().config });
    expect(await screen.findByRole("navigation", { name: "Abschnitte" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/usecases/42");
  });

  it("zeigt Fehler des Backends beim Anlegen", async () => {
    const { user } = renderApp("/usecases", { routes: { "GET /usecases": [], "POST /usecases": fail(409, "Kürzel 'test' ist schon vergeben") } });
    await user.click(await screen.findByRole("button", { name: "Neuer Anwendungsfall" }));
    await user.type(screen.getByRole("textbox", { name: "Name" }), "Test");
    await user.click(screen.getByRole("button", { name: "Anlegen" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Kürzel 'test' ist schon vergeben");
  });

  it("hat keine erkennbaren Barrieren", async () => {
    renderApp("/usecases", { routes: { "GET /usecases": fx.useCases() } });
    await screen.findByRole("table");
    await expectNoA11yViolations();
  });
});
