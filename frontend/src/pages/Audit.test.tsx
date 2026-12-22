import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { AuditEntry } from "../api";
import { requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

describe("Protokoll", () => {
  it("zeigt Aktionen auf Deutsch, Ziele als Links und Einzelheiten lesbar", async () => {
    renderApp("/audit", { routes: { "GET /audit": fx.audit() } });
    const table = await screen.findByRole("table", { name: "Protokolleinträge, neueste zuerst" });
    const corrected = within(table).getByText("Felder korrigiert").closest("tr")!;
    expect(corrected).toHaveTextContent("review.corrected");
    expect(within(corrected).getByRole("link", { name: /^Vorgang \d+$/ })).toHaveAttribute("href", expect.stringMatching(/^\/inbox\/\d+$/));
    expect(corrected).toHaveTextContent("Felder: policy_number");
    const delivered = within(table).getByText("Zugestellt").closest("tr")!;
    expect(within(delivered).getByRole("link", { name: "Vorgang 1" })).toHaveAttribute("href", "/inbox/1");
    expect(within(table).getByText("Neue Version gespeichert").closest("tr")).toHaveTextContent("Notiz: Hinweis zu Schadennummern");
  });

  it("filtert nach Bereich über das Backend", async () => {
    const { user } = renderApp("/audit", {
      routes: { "GET /audit": ({ query }: { query: URLSearchParams }) => fx.audit().filter((a) => a.action.startsWith(query.get("action") ?? "")) },
    });
    await screen.findByRole("table");
    await user.selectOptions(screen.getByRole("combobox", { name: "Bereich" }), "API-Keys");
    await waitFor(() => expect(requests("GET", "/audit").slice(-1)[0].query.get("action")).toBe("api_key."));
    await waitFor(() => expect(screen.queryByText("Felder korrigiert")).not.toBeInTheDocument());
    expect(screen.getByText("API-Key widerrufen")).toBeInTheDocument();
    await user.selectOptions(screen.getByRole("combobox", { name: "Bereich" }), "Nachfragen");
    expect(await screen.findByText("Keine Einträge in diesem Bereich")).toBeInTheDocument();
  });

  it("lädt weitere Seiten", async () => {
    const page = (offset: number): AuditEntry[] =>
      Array.from({ length: offset === 0 ? 100 : 5 }, (_, i) => ({ ...fx.audit()[0], id: offset + i + 1 }));
    const { user } = renderApp("/audit", { routes: { "GET /audit": ({ query }: { query: URLSearchParams }) => page(Number(query.get("offset"))) } });
    expect(await screen.findByText("100 Einträge angezeigt")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Weitere laden" }));
    expect(await screen.findByText("105 Einträge angezeigt")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Weitere laden" })).not.toBeInTheDocument();
  });

  it("hat keine erkennbaren Barrieren", async () => {
    renderApp("/audit", { routes: { "GET /audit": fx.audit() } });
    await screen.findByRole("table");
    await expectNoA11yViolations();
  });
});
