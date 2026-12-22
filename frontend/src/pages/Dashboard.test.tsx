import { screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { session } from "../api";
import { fail } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

const empty = {
  "GET /usecases": [],
  "GET /jobs/overview": { by_status: {}, total: 0 },
  "GET /mailboxes": [],
  "GET /api-keys": [],
};
const running = {
  "GET /usecases": fx.useCases(),
  "GET /usecases/:id/stats": fx.stats(),
  "GET /mailboxes": [{ id: 1, name: "Schaden" }],
  "GET /api-keys": fx.apiKeys(),
};

describe("Übersicht", () => {
  it("führt neue Admins in drei Schritten durch die Einrichtung", async () => {
    renderApp("/", { routes: empty });
    const steps = await screen.findByRole("region", { name: "Erste Schritte" });
    expect(within(steps).getByText("0 von 3 erledigt")).toBeInTheDocument();
    const headings = within(steps).getAllByRole("heading", { level: 3 }).map((h) => h.textContent);
    expect(headings).toEqual(["Anwendungsfall wählen", "Postfach verbinden", "Ergebnisse prüfen"]);
    expect(within(steps).getByRole("link", { name: "Postfach verbinden" })).toHaveAttribute("href", "/mailboxes");
    expect(within(steps).getByRole("link", { name: "API-Key anlegen" })).toHaveAttribute("href", "/api-keys");
    expect(screen.getByText("Noch kein Anwendungsfall")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Anwendungsfall anlegen" })).toBeInTheDocument();
  });

  it("hakt erledigte Schritte ab und lässt sich ausblenden", async () => {
    const { user } = renderApp("/", { routes: { ...empty, "GET /usecases": fx.useCases(), "GET /usecases/:id/stats": fx.stats() } });
    const steps = await screen.findByRole("region", { name: "Erste Schritte" });
    expect(within(steps).getByText("1 von 3 erledigt")).toBeInTheDocument();
    expect(within(steps).getAllByRole("listitem")[0]).toHaveTextContent("Erledigt");
    expect(within(steps).getAllByRole("listitem")[1]).not.toHaveTextContent("Erledigt");
    await user.click(within(steps).getByRole("button", { name: "Ausblenden" }));
    expect(screen.queryByRole("region", { name: "Erste Schritte" })).not.toBeInTheDocument();
    expect(session.onboardingHidden(fx.meAdmin().current_tenant!.id)).toBe(true);
  });

  it("zeigt keine Einrichtungsschritte, wenn alles läuft", async () => {
    renderApp("/", { routes: running });
    expect(await screen.findByRole("table")).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Erste Schritte" })).not.toBeInTheDocument();
    for (const u of fx.useCases()) expect(screen.getByRole("link", { name: u.name })).toBeInTheDocument();
    expect(screen.getByText("1 Vorgang wartet auf deine Prüfung".replace("1 ", ""))).toBeInTheDocument();
  });

  it("zeigt Prüfern weder Einrichtung noch Admin-Links und fragt keine Admin-Endpunkte ab", async () => {
    renderApp("/", { me: fx.meReviewer(), routes: { "GET /usecases": [], "GET /jobs/overview": { by_status: {}, total: 0 } } });
    expect(await screen.findByText(/Sobald ein Admin einen Anwendungsfall eingerichtet hat/)).toBeInTheDocument();
    expect(screen.queryByRole("region", { name: "Erste Schritte" })).not.toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Anwendungsfälle bearbeiten" })).not.toBeInTheDocument();
  });

  it("meldet Ladefehler verständlich", async () => {
    renderApp("/", { routes: { ...empty, "GET /usecases": fail(500, "Datenbank nicht erreichbar") } });
    expect(await screen.findByRole("alert")).toHaveTextContent("Datenbank nicht erreichbar");
  });

  it("hat keine erkennbaren Barrieren", async () => {
    renderApp("/", { routes: empty });
    await screen.findByRole("region", { name: "Erste Schritte" });
    await expectNoA11yViolations();
  });
});
