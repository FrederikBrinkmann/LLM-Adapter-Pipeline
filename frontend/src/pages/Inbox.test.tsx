import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { JobSummary } from "../api";
import { fail, requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

const failed: JobSummary = { ...fx.jobs().items[0], id: 11, status: "failed", subject: "Kaputte Mail", summary: null, error_message: "Sprachmodell nicht erreichbar" };

function routes(overrides = {}) {
  return {
    "GET /usecases": fx.useCases(),
    "GET /review": fx.review(),
    "GET /jobs": ({ query }: { query: URLSearchParams }) => {
      const status = query.getAll("status");
      const items = [...fx.jobs().items, failed].filter((j) => !status.length || status.includes(j.status));
      return { items, has_more: false };
    },
    "POST /jobs/:id/retry": { ...failed, status: "queued" },
    ...overrides,
  };
}

describe("Posteingang", () => {
  it("zeigt zu prüfende Vorgänge mit Grund", async () => {
    renderApp("/inbox", { routes: routes() });
    const table = await screen.findByRole("table", { name: "Vorgänge zur Prüfung, dringende zuerst" });
    const job = fx.review()[0];
    const row = within(table).getByRole("link", { name: job.summary ?? job.subject ?? "" }).closest("tr")!;
    expect(row).toHaveTextContent("Pflichtfeld fehlt");
    expect(within(row).getByRole("link")).toHaveAttribute("href", `/inbox/${job.id}`);
    expect(screen.getByRole("tab", { name: /Zu prüfen/ })).toHaveAttribute("aria-selected", "true");
  });

  it("filtert alle Vorgänge nach Status, Anwendungsfall und Suche", async () => {
    const { user } = renderApp("/inbox?view=all", { routes: routes() });
    await screen.findByRole("table", { name: "Alle Vorgänge, neueste zuerst" });
    await user.selectOptions(screen.getByRole("combobox", { name: "Status" }), "Zugestellt");
    await waitFor(() => expect(requests("GET", "/jobs").slice(-1)[0].query.get("status")).toBe("delivered"));
    const uc = fx.useCases()[0];
    await user.selectOptions(screen.getByRole("combobox", { name: "Anwendungsfall" }), uc.name);
    await user.type(screen.getByRole("searchbox", { name: "Vorgänge durchsuchen" }), "Wasserschaden{Enter}");
    await waitFor(() => {
      const q = requests("GET", "/jobs").slice(-1)[0].query;
      expect([q.get("status"), q.get("use_case_id"), q.get("q")]).toEqual(["delivered", String(uc.id), "Wasserschaden"]);
    });
    await user.click(screen.getByRole("button", { name: "Filter zurücksetzen" }));
    await waitFor(() => expect(requests("GET", "/jobs").slice(-1)[0].query.get("q")).toBeNull());
  });

  it("lässt Fehlgeschlagenes neu verarbeiten", async () => {
    const { user } = renderApp("/inbox?view=failed", { routes: routes() });
    await user.click(await screen.findByRole("button", { name: "Vorgang 11 neu verarbeiten" }));
    await waitFor(() => expect(requests("POST", "/jobs/11/retry")).toHaveLength(1));
    expect(await screen.findByText("Vorgang 11 wird neu verarbeitet.")).toBeInTheDocument();
  });

  it("zeigt Fehler beim Neuverarbeiten", async () => {
    const { user } = renderApp("/inbox?view=failed", { routes: routes({ "POST /jobs/:id/retry": fail(409, "Nur fehlgeschlagene, abgelehnte oder offene Vorgänge lassen sich neu verarbeiten") }) });
    await user.click(await screen.findByRole("button", { name: "Vorgang 11 neu verarbeiten" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("lassen sich neu verarbeiten");
  });

  it("zeigt passende leere Zustände", async () => {
    renderApp("/inbox", { routes: routes({ "GET /review": [] }) });
    expect(await screen.findByText("Nichts zu prüfen")).toBeInTheDocument();
    expect(screen.getByRole("link", { name: "Beispielmail einliefern" })).toHaveAttribute("href", "/demo");
  });

  it("ist für Prüfer zugänglich und ohne erkennbare Barrieren", async () => {
    renderApp("/inbox", { me: fx.meReviewer(), routes: routes() });
    await screen.findByRole("table");
    await expectNoA11yViolations();
  });

  it("zeigt Spam getrennt mit Gründen und gibt mit „Kein Spam“ frei", async () => {
    const spam: JobSummary = { ...fx.jobs().items[0], id: 21, status: "spam", subject: "Gewinnspiel", summary: null,
      spam: { verdict: "spam", score: 90, reasons: ["Sperrliste", "Inhalt für Erwachsene"] },
      sender_trust: { level: "suspicious", label: "verdächtig", score: 5 }, injection_suspected: false };
    const { user } = renderApp("/inbox?view=spam", { routes: routes({
      "GET /jobs": ({ query }: { query: URLSearchParams }) => ({ items: query.get("status") === "spam" ? [spam] : [], has_more: false }),
      "POST /review/:id/not-spam": { ...spam, status: "queued" },
    }) });
    const table = await screen.findByRole("table", { name: "Als Spam aussortierte Vorgänge" });
    const row = within(table).getByRole("link", { name: "Gewinnspiel" }).closest("tr")!;
    expect(row).toHaveTextContent("Sperrliste, Inhalt für Erwachsene");
    expect(within(row).getByText("Absender: verdächtig")).toBeInTheDocument();
    await user.click(within(row).getByRole("button", { name: "Vorgang 21 ist kein Spam" }));
    await waitFor(() => expect(requests("POST", "/review/21/not-spam")).toHaveLength(1));
    expect(await screen.findByText("Vorgang 21 wird normal verarbeitet.")).toBeInTheDocument();
  });
});
