import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

const tenant = fx.tenants()[0];
function routes() {
  return {
    "GET /tenants": fx.tenants(),
    "DELETE /tenants/:id": { ok: true },
    "PATCH /tenants/:id": ({ body }: { body: unknown }) => ({ ...tenant, ...(body as object) }),
    "POST /tenants": ({ body }: { body: { name: string; slug: string } }) => ({ ...tenant, id: 9, name: body.name, slug: body.slug }),
  };
}

describe("Mandanten", () => {
  it("ist nur für Superadmins", async () => {
    renderApp("/tenants", { routes: { "GET /account": fx.account() } });
    expect(await screen.findByText("Nur für Superadmins.")).toBeInTheDocument();
  });

  it("löscht erst, wenn das Kürzel eingetippt ist", async () => {
    const { user } = renderApp("/tenants", { me: fx.meSuperadmin(), routes: routes() });
    await user.click(await screen.findByRole("button", { name: `Mandant „${tenant.name}“ löschen` }));
    const dialog = screen.getByRole("dialog", { name: `Mandant „${tenant.name}“ löschen?` });
    const input = within(dialog).getByRole("textbox", { name: `Zum Bestätigen ${tenant.slug} eingeben` });
    await user.click(within(dialog).getByRole("button", { name: "Endgültig löschen" }));
    expect(input).toHaveAccessibleDescription(`Bitte „${tenant.slug}“ genau so eingeben.`);
    expect(requests("DELETE", `/tenants/${tenant.id}`)).toHaveLength(0);
    await user.type(input, tenant.slug);
    await user.click(within(dialog).getByRole("button", { name: "Endgültig löschen" }));
    await waitFor(() => expect(requests("DELETE", `/tenants/${tenant.id}`)).toHaveLength(1));
  });

  it("prüft Name und Kürzel beim Anlegen mit deutschen Meldungen", async () => {
    const { user } = renderApp("/tenants", { me: fx.meSuperadmin(), routes: routes() });
    await user.click(await screen.findByRole("button", { name: "Neuer Mandant" }));
    const dialog = screen.getByRole("dialog", { name: "Neuer Mandant" });
    await user.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(within(dialog).getByRole("textbox", { name: "Name" })).toHaveAccessibleDescription("Bitte einen Namen eingeben.");
    const slug = within(dialog).getByRole("textbox", { name: "Kürzel" });
    expect(slug).toHaveAccessibleDescription(/Bitte ein Kürzel eingeben/);

    await user.type(within(dialog).getByRole("textbox", { name: "Name" }), "Müller & Söhne");
    expect(slug).toHaveValue("mueller-soehne");
    await user.clear(slug);
    await user.type(slug, "-falsch");
    await user.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    expect(slug).toHaveAccessibleDescription(/nur Kleinbuchstaben, Ziffern und Bindestrich/);
    expect(requests("POST", "/tenants")).toHaveLength(0);

    await user.clear(slug);
    await user.type(slug, "mueller");
    await user.type(within(dialog).getByRole("textbox", { name: "E-Mail" }), "chefin@mueller.de");
    await user.type(within(dialog).getByLabelText("Passwort"), "lang-genug-123");
    await user.click(within(dialog).getByRole("button", { name: "Anlegen" }));
    await waitFor(() => expect(requests("POST", "/tenants")).toHaveLength(1));
    expect(requests("POST", "/tenants")[0].body).toMatchObject({ name: "Müller & Söhne", slug: "mueller", admin_email: "chefin@mueller.de" });
  });

  it("fragt vor dem Deaktivieren nach", async () => {
    const { user } = renderApp("/tenants", { me: fx.meSuperadmin(), routes: routes() });
    await user.click(await screen.findByRole("button", { name: `Mandant „${tenant.name}“ bearbeiten` }));
    const dialog = screen.getByRole("dialog", { name: "Mandant bearbeiten" });
    await user.click(within(dialog).getByRole("checkbox", { name: "Aktiv" }));
    await user.click(within(dialog).getByRole("button", { name: "Speichern" }));
    const ask = await screen.findByRole("dialog", { name: "Mandant deaktivieren?" });
    await user.click(within(ask).getByRole("button", { name: "Deaktivieren" }));
    await waitFor(() => expect(requests("PATCH", `/tenants/${tenant.id}`)[0]?.body).toEqual({ name: tenant.name, active: false }));
  });

  it("hat keine erkennbaren Barrieren", async () => {
    renderApp("/tenants", { me: fx.meSuperadmin(), routes: routes() });
    await screen.findByRole("table");
    await expectNoA11yViolations();
  });
});
