import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { fail, requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

function routes(overrides = {}) {
  return {
    "GET /tenant/limits": fx.limits(),
    "GET /health": fx.health(),
    "GET /models": fx.models(),
    "PATCH /tenant/settings": fx.tenants()[0],
    "DELETE /demo-target/records": fx.demoCleared(),
    ...overrides,
  };
}

describe("Einstellungen", () => {
  it("zeigt Grenzen und Verbrauch verständlich", async () => {
    renderApp("/settings", { routes: routes({ "GET /tenant/limits": { ...fx.limits(), max_mailboxes: { used: 3, limit: 3 } } }) });
    const card = await screen.findByRole("region", { name: "Grenzen und Verbrauch" });
    const uc = fx.limits().max_use_cases;
    expect(await within(card).findByRole("meter", { name: "Anwendungsfälle" })).toHaveAttribute("value", String(uc.used));
    expect(within(card).getByText(`${uc.used} von ${uc.limit}`)).toBeInTheDocument();
    expect(within(card).getByText("3 von 3 – ausgeschöpft")).toBeInTheDocument();
  });

  it("zeigt Version und Sprachmodelle des Servers", async () => {
    renderApp("/settings", { routes: routes() });
    const card = await screen.findByRole("region", { name: "System" });
    expect(await within(card).findByText(fx.health().version)).toBeInTheDocument();
    for (const m of fx.models()) expect(within(card).getByText(m.display_name)).toBeInTheDocument();
    expect(within(card).getByText("Standard")).toBeInTheDocument();
  });

  it("speichert den Absender mit Rückmeldung", async () => {
    const { user } = renderApp("/settings", { routes: routes() });
    const form = await screen.findByRole("form", { name: "Absender für Nachfragen" });
    const name = within(form).getByRole("textbox", { name: "Absendername" });
    await user.clear(name);
    await user.type(name, "Team Schaden");
    await user.click(within(form).getByRole("button", { name: "Speichern" }));
    expect(await screen.findByText("Absender gespeichert.")).toBeInTheDocument();
    expect(requests("PATCH", "/tenant/settings")[0].body).toMatchObject({ sender_name: "Team Schaden" });
  });

  it("leert das Demo-Zielsystem erst nach Bestätigung", async () => {
    const { user } = renderApp("/settings", { routes: routes() });
    const card = await screen.findByRole("region", { name: "Demo-Zielsystem" });
    await user.click(within(card).getByRole("button", { name: "Datensätze löschen" }));
    const ask = screen.getByRole("dialog", { name: "Demo-Zielsystem leeren?" });
    await user.click(within(ask).getByRole("button", { name: "Datensätze löschen" }));
    await waitFor(() => expect(requests("DELETE", "/demo-target/records")).toHaveLength(1));
    expect(requests("DELETE", "/demo-target/records")[0].query.get("tenant")).toBe(fx.meAdmin().current_tenant!.slug);
    expect(await screen.findByText("3 Datensätze im Demo-Zielsystem gelöscht.")).toBeInTheDocument();
  });

  it("zeigt Fehler einzelner Bereiche, ohne die Seite zu verlieren", async () => {
    renderApp("/settings", { routes: routes({ "GET /tenant/limits": fail(403, "Keine Berechtigung") }) });
    expect(await screen.findByRole("alert")).toHaveTextContent("Keine Berechtigung");
    expect(screen.getByRole("region", { name: "System" })).toBeInTheDocument();
  });

  it("hat keine erkennbaren Barrieren", async () => {
    renderApp("/settings", { routes: routes() });
    await screen.findByRole("meter", { name: "Anwendungsfälle" });
    await expectNoA11yViolations();
  });

  it("speichert Spamfilter und erlaubte Link-Domains", async () => {
    const { user } = renderApp("/settings", { routes: routes() });
    const card = await screen.findByRole("form", { name: "Spamfilter und Links" });
    const threshold = within(card).getByLabelText("Spam ab Punkten");
    await user.clear(threshold);
    await user.type(threshold, "80");
    await user.type(within(card).getByLabelText("Erlaubte Link-Domains in Antworten"), "kunde-ag.example\nformulare.example");
    await user.click(within(card).getByRole("button", { name: "Speichern" }));
    await waitFor(() => expect(requests("PATCH", "/tenant/settings")).toHaveLength(1));
    expect(requests("PATCH", "/tenant/settings")[0].body).toEqual({
      spam_filter: { enabled: true, threshold: 80, suspect_threshold: 40 },
      url_allowlist: ["kunde-ag.example", "formulare.example"],
    });
  });

  it("gibt externe Modelle einzeln und erst nach Bestätigung des Hinweistexts frei", async () => {
    const models = [
      ...fx.models().map((m) => ({ ...m, external: false, allowed: true })),
      { model_id: "deepseek-flash", display_name: "DeepSeek", provider: "openai_compatible", experimental: true, is_default: false,
        data_location: "cn" as const, third_country: true, allowed: false, external: true, test_data_only: true,
        location_note: "China, kein Angemessenheitsbeschluss: nur Test- und Beispieldaten",
        opt_in_text: "Nur für Test- und Beispieldaten. Keine echten personenbezogenen Daten: Übermittlung nach China ohne Angemessenheitsbeschluss, kein wirksamer Schutz möglich." },
    ];
    const { user } = renderApp("/settings", { routes: routes({ "GET /models": models, "POST /tenant/model-opt-ins/:id": fx.tenants()[0] }) });
    const card = await screen.findByRole("region", { name: "Ort der Verarbeitung und KI-Kennzeichnung" });
    const list = await within(card).findByRole("list", { name: "Externe Sprachmodelle" });
    expect(within(list).getByText("nur Testdaten")).toBeInTheDocument();
    await user.click(within(list).getByRole("button", { name: "Freigeben …" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText(/Übermittlung nach China ohne Angemessenheitsbeschluss/)).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Bestätigen und freigeben" }));
    await waitFor(() => expect(requests("POST", "/tenant/model-opt-ins/deepseek-flash")).toHaveLength(1));
    expect(requests("POST", "/tenant/model-opt-ins/deepseek-flash")[0].body).toEqual({ acknowledged: true });
  });

  it("stellt Berufsgeheimnisträger und KI-Kennzeichnung ein", async () => {
    const { user } = renderApp("/settings", { routes: routes() });
    const card = await screen.findByRole("region", { name: "Ort der Verarbeitung und KI-Kennzeichnung" });
    expect(within(card).getByLabelText(/KI-Entwürfe beim Versand maschinenlesbar kennzeichnen/)).toBeChecked();
    await user.click(within(card).getByLabelText(/Sichtbare Zeile/));
    await waitFor(() => expect(requests("PATCH", "/tenant/settings")).toHaveLength(1));
    expect(requests("PATCH", "/tenant/settings")[0].body).toEqual({ ai_footer: true });
    await user.click(within(card).getByLabelText(/Berufsgeheimnisträger/));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Einstellen" }));
    await waitFor(() => expect(requests("PATCH", "/tenant/settings")).toHaveLength(2));
    expect(requests("PATCH", "/tenant/settings")[1].body).toEqual({ professional_secrecy: true });
  });

  it("löscht alle Daten eines Absenders nach Bestätigung", async () => {
    const { user } = renderApp("/settings", { routes: routes({ "POST /jobs/delete-by-sender": { deleted: 3 } }) });
    const card = await screen.findByRole("form", { name: "Daten eines Absenders löschen" });
    await user.type(within(card).getByLabelText("E-Mail-Adresse oder Domain"), "Kim@Example.org");
    await user.click(within(card).getByRole("button", { name: "Löschen …" }));
    await user.click(within(await screen.findByRole("dialog")).getByRole("button", { name: "Endgültig löschen" }));
    await waitFor(() => expect(requests("POST", "/jobs/delete-by-sender")).toHaveLength(1));
    expect(requests("POST", "/jobs/delete-by-sender")[0].body).toEqual({ sender: "kim@example.org", confirm: true });
    expect(await screen.findByText("3 Vorgänge gelöscht.")).toBeInTheDocument();
  });
});
