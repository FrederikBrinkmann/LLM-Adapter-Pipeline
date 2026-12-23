import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

describe("Zielsysteme", () => {
  it("listet Demo-Zielsysteme mit Sammlung und testet sie", async () => {
    const first = fx.connectors()[0];
    const { user } = renderApp("/connectors", {
      routes: {
        "GET /connectors": fx.connectors(),
        "GET /connectors/templates": fx.connectorTemplates(),
        "POST /connectors/:id/test": { ok: true, status_code: 201, body: { id: 1 }, reference: "1" },
      },
    });
    const table = await screen.findByRole("table");
    const row = within(table).getByText(first.name).closest("tr")!;
    expect(row).toHaveTextContent(`Sammlung ${(first.config as { collection: string }).collection}`);
    await user.click(within(row).getByRole("button", { name: "Testen" }));
    await waitFor(() => expect(requests("POST", `/connectors/${first.id}/test`)).toHaveLength(1));
    expect(await screen.findByRole("dialog", { name: `Test: ${first.name}` })).toHaveTextContent("Erfolgreich");
  });

  it("legt ein Zielsystem aus einer Vorlage an: Karten ohne Logos, Hilfetexte, Geheimnis", async () => {
    const created = fx.connectors().find((c) => c.name === "Zammad Support")!;
    const { user } = renderApp("/connectors", {
      routes: {
        "GET /connectors": fx.connectors(),
        "GET /connectors/templates": fx.connectorTemplates(),
        "POST /connectors/from-template": created,
      },
    });
    await user.click(await screen.findByRole("button", { name: "Aus Vorlage anlegen" }));
    const picker = await screen.findByRole("dialog", { name: "Aus Vorlage anlegen" });
    const cards = within(within(picker).getByRole("list", { name: "Vorlagen" })).getAllByRole("button");
    expect(cards.map((c) => c.querySelector(".tpl-name")?.textContent)).toEqual(
      ["Zammad", "Microsoft Teams", "n8n", "Make", "Lexware Office", "sevDesk", "Jira Cloud"],
    );
    expect(picker.querySelectorAll("img, svg image")).toHaveLength(0);
    expect(within(picker).getAllByText("Vier Augen bei Hochrisiko")).toHaveLength(2);
    await expectNoA11yViolations();

    await user.click(cards[0]);
    const form = await screen.findByRole("dialog", { name: "Zammad einrichten" });
    expect(form).toHaveTextContent("GET /api/v1/users/me");
    expect(within(form).getByText("Ohne Pfad, z. B. https://support.firma.de")).toBeInTheDocument();
    expect(within(form).getByLabelText(/^Gruppe/)).toHaveValue("Users");
    await user.type(within(form).getByLabelText(/^Adresse der Zammad-Instanz/), "https://support.example.org");
    await user.type(within(form).getByLabelText(/^Zugriffstoken/), "geheim-token");
    await expectNoA11yViolations();
    await user.click(within(form).getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(requests("POST", "/connectors/from-template")).toHaveLength(1));
    expect(requests("POST", "/connectors/from-template")[0].body).toEqual({
      template: "zammad", name: "Zammad", active: true, secrets: { api_key: "geheim-token" },
      values: { base_url: "https://support.example.org", group: "Users", internal: true, fallback_customer: "", extra_tags: "" },
    });
  });

  it("testet die Verbindung einer Vorlage und zeigt Fehler ohne Antwort des Zielsystems", async () => {
    const zammad = fx.connectors().find((c) => c.name === "Zammad Support")!;
    const { user } = renderApp("/connectors", {
      routes: {
        "GET /connectors": fx.connectors(),
        "GET /connectors/templates": fx.connectorTemplates(),
        "POST /connectors/:id/check": { ok: false, status_code: 429, error: "Zielsystem drosselt die Anfragen (HTTP 429)", retry_after: 30, mode: "check" },
      },
    });
    const table = await screen.findByRole("table");
    const row = within(table).getByText("Zammad Support").closest("tr")!;
    expect(row).toHaveTextContent("Zammad");
    await user.click(within(row).getByRole("button", { name: "Verbindung testen" }));
    await waitFor(() => expect(requests("POST", `/connectors/${zammad.id}/check`)).toHaveLength(1));
    const dialog = await screen.findByRole("dialog", { name: "Verbindung: Zammad Support" });
    expect(dialog).toHaveTextContent("Fehlgeschlagen");
    expect(dialog).toHaveTextContent("Neuer Versuch frühestens in 30 s");
    expect(dialog).toHaveTextContent("Geprüft wurde nur die Anmeldung");
  });

  it("bearbeitet ein Zielsystem aus einer Vorlage im Vorlagenformular", async () => {
    const zammad = fx.connectors().find((c) => c.name === "Zammad Support")!;
    const { user } = renderApp("/connectors", {
      routes: {
        "GET /connectors": fx.connectors(),
        "GET /connectors/templates": fx.connectorTemplates(),
        "PATCH /connectors/:id/template": zammad,
        "POST /connectors/:id/check": { ok: true, status_code: 200, message: "Anmeldung erfolgreich", mode: "check" },
      },
    });
    const row = (await screen.findByText("Zammad Support")).closest("tr")!;
    await user.click(within(row).getByRole("button", { name: "Bearbeiten" }));
    const form = await screen.findByRole("dialog", { name: "Zammad bearbeiten" });
    expect(within(form).getByLabelText(/^Gruppe/)).toHaveValue("Service");
    expect(within(form).getByLabelText(/^Zugriffstoken/)).toHaveAttribute("placeholder", "gesetzt – leer lassen zum Behalten");
    await user.click(within(form).getByRole("button", { name: "Verbindung testen" }));
    expect(await within(form).findByText("Anmeldung erfolgreich (HTTP 200)")).toBeInTheDocument();
    await user.click(within(form).getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(requests("PATCH", `/connectors/${zammad.id}/template`)).toHaveLength(1));
    expect(requests("PATCH", `/connectors/${zammad.id}/template`)[0].body).toMatchObject({ name: "Zammad Support", secrets: {} });
  });

  it("zeigt einen leeren Zustand", async () => {
    renderApp("/connectors", { routes: { "GET /connectors": [], "GET /connectors/templates": fx.connectorTemplates() } });
    expect(await screen.findByText("Noch kein Zielsystem")).toBeInTheDocument();
    await expectNoA11yViolations();
  });
});
