import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import type { Member } from "../api";
import { fail, requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

const colleague: Member = { ...fx.members()[0], user_id: 7, email: "kim@example.org", name: "Kim Prüfer", role: "reviewer" };

function routes(overrides = {}) {
  return {
    "GET /members": [...fx.members(), colleague],
    "GET /invites": fx.invites(),
    "PATCH /members/:id": ({ body }: { body: unknown }) => ({ ...colleague, ...(body as object) }),
    "DELETE /members/:id": { ok: true },
    "DELETE /invites/:id": { ...fx.invites()[0], status: "revoked" },
    "POST /invites": fx.createdInvite(),
    ...overrides,
  };
}

describe("Mitglieder", () => {
  it("listet Mitglieder und offene Einladungen", async () => {
    renderApp("/members", { routes: routes() });
    expect(await screen.findByText("kim@example.org")).toBeInTheDocument();
    expect(screen.getByText("(du)")).toBeInTheDocument();
    expect(screen.getByText(fx.invites()[0].email)).toBeInTheDocument();
    expect(screen.getByText("offen")).toBeInTheDocument();
  });

  it("ändert Rollen mit Rückmeldung", async () => {
    const { user } = renderApp("/members", { routes: routes() });
    await user.selectOptions(await screen.findByRole("combobox", { name: "Rolle von kim@example.org" }), "admin");
    expect(await screen.findByText(/Kim Prüfer ist jetzt Admin/)).toBeInTheDocument();
    expect(requests("PATCH", "/members/7")[0].body).toEqual({ role: "admin" });
  });

  it("entfernt Mitglieder erst nach Bestätigung", async () => {
    const { user } = renderApp("/members", { routes: routes() });
    await user.click(await screen.findByRole("button", { name: "Kim Prüfer entfernen" }));
    const dialog = screen.getByRole("dialog", { name: "Mitglied entfernen?" });
    expect(dialog).toHaveTextContent("Kim Prüfer verliert den Zugriff");
    await user.click(within(dialog).getByRole("button", { name: "Abbrechen" }));
    expect(requests("DELETE", "/members/7")).toHaveLength(0);
    await user.click(screen.getByRole("button", { name: "Kim Prüfer entfernen" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Entfernen" }));
    await waitFor(() => expect(requests("DELETE", "/members/7")).toHaveLength(1));
  });

  it("zeigt Fehler des Backends auf Deutsch, z. B. beim letzten Admin", async () => {
    const { user } = renderApp("/members", { routes: routes({ "PATCH /members/:id": fail(409, "Der letzte Admin kann nicht herabgestuft werden") }) });
    await user.selectOptions(await screen.findByRole("combobox", { name: "Rolle von demo@inbound.local" }), "reviewer");
    expect(await screen.findByRole("alert")).toHaveTextContent("Der letzte Admin kann nicht herabgestuft werden");
  });

  it("zieht Einladungen nach Bestätigung zurück", async () => {
    const { user } = renderApp("/members", { routes: routes() });
    const invite = fx.invites()[0];
    await user.click(await screen.findByRole("button", { name: `Einladung an ${invite.email} zurückziehen` }));
    await user.click(within(screen.getByRole("dialog", { name: "Einladung zurückziehen?" })).getByRole("button", { name: "Zurückziehen" }));
    await waitFor(() => expect(requests("DELETE", `/invites/${invite.id}`)).toHaveLength(1));
    expect(await screen.findByText(`Einladung an ${invite.email} zurückgezogen.`)).toBeInTheDocument();
  });

  it("prüft die E-Mail der Einladung und zeigt den Link einmal", async () => {
    const { user } = renderApp("/members", { routes: routes() });
    await user.click(await screen.findByRole("button", { name: "Einladen" }));
    const dialog = screen.getByRole("dialog", { name: "Einladen" });
    const email = within(dialog).getByRole("textbox", { name: "E-Mail" });
    await user.type(email, "kein-at-zeichen");
    await user.click(within(dialog).getByRole("button", { name: "Link erzeugen" }));
    expect(email).toHaveAccessibleDescription(/Das sieht nicht wie eine E-Mail-Adresse aus/);
    expect(requests("POST", "/invites")).toHaveLength(0);

    await user.clear(email);
    await user.type(email, "pruefer@example.org");
    await user.click(within(dialog).getByRole("button", { name: "Link erzeugen" }));
    const link = await screen.findByRole("dialog", { name: "Einladungslink" });
    expect(within(link).getByRole("textbox", { name: "Einladungslink" })).toHaveValue(fx.createdInvite().link);
    expect(requests("POST", "/invites")[0].body).toEqual({ email: "pruefer@example.org", role: "reviewer" });
  });

  it("hat keine erkennbaren Barrieren", async () => {
    renderApp("/members", { routes: routes() });
    await screen.findByText("kim@example.org");
    await expectNoA11yViolations();
  });
});
