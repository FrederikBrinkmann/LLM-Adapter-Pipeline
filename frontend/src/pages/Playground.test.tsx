import { screen, waitFor } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

const uc = fx.useCase();
const routes = {
  "GET /usecases": fx.useCases(),
  "GET /usecases/:id": uc,
  "GET /usecases/:id/samples": fx.samples(),
  "GET /models": fx.models(),
  "POST /usecases/:id/dry-run": fx.dryRun(),
};

describe("Ausprobieren", () => {
  it("wertet eine Beispielmail aus, ohne etwas zu speichern", async () => {
    const { user } = renderApp(`/playground?usecase=${uc.id}`, { routes, me: fx.meReviewer() });
    expect(await screen.findByRole("heading", { name: "Ausprobieren", level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole("link", { name: "Anwendungsfall bearbeiten" })).not.toBeInTheDocument();
    const sample = fx.samples()[0];
    await user.selectOptions(await screen.findByRole("combobox", { name: "Beispielmail" }), sample.title);
    await waitFor(() => expect(requests("POST", `/usecases/${uc.id}/dry-run`)).toHaveLength(1));
    expect(requests("POST", `/usecases/${uc.id}/dry-run`)[0].body).toMatchObject({ text: sample.text, config: null });
    expect(await screen.findByText(fx.dryRun().result.category_label)).toBeInTheDocument();
    expect(requests("POST", "/ingest")).toHaveLength(0);
  });

  it("zeigt Admins den Weg zum Bearbeiten", async () => {
    renderApp(`/playground?usecase=${uc.id}`, { routes });
    expect(await screen.findByRole("link", { name: "Anwendungsfall bearbeiten" })).toHaveAttribute("href", `/usecases/${uc.id}`);
  });

  it("erklärt den leeren Zustand", async () => {
    renderApp("/playground", { routes: { ...routes, "GET /usecases": [] } });
    expect(await screen.findByText("Noch kein Anwendungsfall")).toBeInTheDocument();
  });

  it("hat keine erkennbaren Barrieren", async () => {
    renderApp(`/playground?usecase=${uc.id}`, { routes });
    await screen.findByRole("combobox", { name: "Beispielmail" });
    await expectNoA11yViolations();
  });
});
