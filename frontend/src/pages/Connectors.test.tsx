import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

describe("Zielsysteme", () => {
  it("listet Demo-Zielsysteme mit Sammlung und testet sie", async () => {
    const first = fx.connectors()[0];
    const { user } = renderApp("/connectors", {
      routes: { "GET /connectors": fx.connectors(), "POST /connectors/:id/test": { ok: true, status_code: 201, body: { id: 1 }, reference: "1" } },
    });
    const table = await screen.findByRole("table");
    const row = within(table).getByText(first.name).closest("tr")!;
    expect(row).toHaveTextContent(`Sammlung ${(first.config as { collection: string }).collection}`);
    await user.click(within(row).getByRole("button", { name: "Testen" }));
    await waitFor(() => expect(requests("POST", `/connectors/${first.id}/test`)).toHaveLength(1));
    expect(await screen.findByRole("dialog", { name: `Test: ${first.name}` })).toHaveTextContent("Erfolgreich");
  });

  it("zeigt einen leeren Zustand", async () => {
    renderApp("/connectors", { routes: { "GET /connectors": [] } });
    expect(await screen.findByText("Noch kein Zielsystem")).toBeInTheDocument();
    await expectNoA11yViolations();
  });
});
