import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { UseCaseVersion } from "../api";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

const uc = fx.useCase();
function routes(overrides = {}) {
  return {
    "GET /usecases/:id": uc,
    "GET /connectors": fx.connectors(),
    "GET /models": fx.models(),
    "GET /mailboxes": [],
    "GET /usecases/:id/versions": fx.versions(),
    "GET /usecases/:id/versions/:version": ({ params }: { params: Record<string, string> }): UseCaseVersion =>
      params.version === "1" ? fx.version1() : { ...fx.versions()[0], config: uc.config },
    "GET /usecases/:id/stats": fx.stats(),
    "POST /usecases/validate": { ok: true },
    ...overrides,
  };
}

async function openSection(user: ReturnType<typeof renderApp>["user"], name: string) {
  const nav = await screen.findByRole("navigation", { name: "Abschnitte" });
  await user.click(within(nav).getByRole("button", { name }));
}

describe("Anwendungsfall bearbeiten", () => {
  it("zeigt die Auswertung mit Korrekturen je Feld", async () => {
    const { user } = renderApp(`/usecases/${uc.id}`, { routes: routes() });
    await openSection(user, "Auswertung");
    expect(await screen.findByText("ohne Eingriff zugestellt")).toBeInTheDocument();
    expect(screen.getByText("50 %")).toBeInTheDocument();
    const table = screen.getByRole("table", { name: "Korrekturen je Feld" });
    const row = within(table).getAllByRole("row")[1];
    expect(row).toHaveTextContent("Versicherungsscheinnummer");
    expect(row).toHaveTextContent("Personenschaden");
    expect(row).toHaveTextContent("1×");
  });

  it("zeigt einen leeren Zustand ohne Vorgänge", async () => {
    const { user } = renderApp(`/usecases/${uc.id}`, { routes: routes({ "GET /usecases/:id/stats": { ...fx.stats(), total: 0, corrections: [] } }) });
    await openSection(user, "Auswertung");
    expect(await screen.findByText("Noch keine Vorgänge")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Beispielmail vorführen" })).toHaveAttribute("href", `/demo?usecase=${uc.id}`);
  });

  it("vergleicht Versionen und lädt eine ältere in den Editor", async () => {
    const { user } = renderApp(`/usecases/${uc.id}`, { routes: routes() });
    await openSection(user, "Versionen");
    expect(await screen.findByText("Hinweis zu Schadennummern")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Version 2 mit Version 1 vergleichen" }));
    const dialog = screen.getByRole("dialog", { name: "Versionen vergleichen" });
    expect(await within(dialog).findByText(/1 Zeile hinzugefügt, 1 entfernt/)).toBeInTheDocument();
    const diff = within(dialog).getByLabelText("Unterschiede zwischen Version 1 und 2");
    expect(diff).toHaveTextContent("hinzugefügt:");
    expect(diff).toHaveTextContent("Schadennummern beginnen mit S-.");

    await user.selectOptions(within(dialog).getByRole("combobox", { name: "Nachher" }), "1");
    expect(await within(dialog).findByText(/Keine Unterschiede/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Version 1 in den Editor laden" }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByText("Nicht gespeichert")).toBeInTheDocument();
  });

  it("entfernt eine Kategorie erst nach Bestätigung", async () => {
    const { user } = renderApp(`/usecases/${uc.id}`, { routes: routes() });
    const nav = await screen.findByRole("navigation", { name: "Abschnitte" });
    expect(within(nav).getByRole("button", { name: /^Sachschaden/ })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Kategorie entfernen" }));
    const ask = screen.getByRole("dialog", { name: "Kategorie „Sachschaden“ entfernen?" });
    await user.click(within(ask).getByRole("button", { name: "Abbrechen" }));
    expect(within(nav).getByRole("button", { name: /^Sachschaden/ })).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Kategorie entfernen" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Entfernen" }));
    await waitFor(() => expect(within(nav).queryByRole("button", { name: /^Sachschaden/ })).not.toBeInTheDocument());
    expect(screen.getByText("Nicht gespeichert")).toBeInTheDocument();
  });

  it("zeigt im Abschnitt Maileingang die Adresse der App", async () => {
    const { user } = renderApp(`/usecases/${uc.id}`, { routes: routes() });
    await openSection(user, "Maileingang");
    expect(screen.getByText(/curl -X POST/)).toHaveTextContent(`${window.location.origin}/api/ingest`);
    expect(screen.getByText(/curl -X POST/)).toHaveTextContent(`"use_case": "${uc.slug}"`);
  });

  it("hat keine erkennbaren Barrieren", async () => {
    const { user } = renderApp(`/usecases/${uc.id}`, { routes: routes() });
    await openSection(user, "Auswertung");
    await screen.findByText("ohne Eingriff zugestellt");
    await expectNoA11yViolations();
  });
});
