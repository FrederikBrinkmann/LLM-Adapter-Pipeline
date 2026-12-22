import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { fail, requests } from "./test/api-mock";
import { fx } from "./test/fixtures";
import { renderApp } from "./test/render";

describe("Anmeldung und Zugang", () => {
  it("zeigt ohne Sitzung die Anmeldung und meldet im Entwicklungsmodus mit Passwort an", async () => {
    let me: ReturnType<typeof fx.meAdmin> | null = null;
    const { user } = renderApp("/settings", {
      me: null,
      routes: {
        "GET /auth/me": () => me ?? fail(401, { code: "not_authenticated", message: "Nicht angemeldet" }),
        "POST /auth/login": () => { me = fx.meAdmin(); return { access_token: "x", token_type: "bearer", user: me.user }; },
        "GET /tenant/limits": fx.limits(), "GET /health": fx.health(), "GET /models": fx.models(),
      },
    });
    expect(await screen.findByRole("heading", { name: "Anmelden" })).toBeInTheDocument();
    await user.type(screen.getByLabelText("E-Mail"), "demo@inbound.local");
    await user.type(screen.getByLabelText("Passwort"), "geheim-geheim");
    await user.click(screen.getByRole("button", { name: "Anmelden" }));
    await waitFor(() => expect(requests("POST", "/auth/login")).toHaveLength(1));
    // Nach der Anmeldung geht es zur ursprünglich aufgerufenen Seite
    expect(await screen.findByRole("heading", { level: 1, name: "Einstellungen" })).toBeInTheDocument();
  });

  it("verlangt erst die Nutzungsbedingungen", async () => {
    const me = fx.meAdmin();
    me.terms = { ...me.terms, required: true, accepted_version: null };
    renderApp("/", { me });
    expect(await screen.findByRole("heading", { name: "Willkommen bei Inbound Lab" })).toBeInTheDocument();
    expect(screen.queryByRole("navigation", { name: "Hauptnavigation" })).not.toBeInTheDocument();
  });

  it("zeigt Mitgliedern ohne Mandant, wie es weitergeht", async () => {
    const me = fx.meReviewer();
    me.tenants = []; me.current_tenant = null; me.current_role = null;
    renderApp("/konto", { me, routes: { "GET /account": fx.account() } });
    const main = await screen.findByRole("main");
    expect(await within(main).findByText(/Du gehörst noch zu keinem Mandanten/)).toBeInTheDocument();
  });
});
