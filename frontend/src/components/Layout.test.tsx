import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

const accountRoutes = { "GET /account": fx.account() };

async function navigation() {
  return within(await screen.findByRole("navigation", { name: "Hauptnavigation" }));
}

function linkNames(nav: ReturnType<typeof within>) {
  return nav.getAllByRole("link").map((l: HTMLElement) => l.textContent?.replace(/\d+.*$/, "").trim());
}

describe("Navigation", () => {
  it("zeigt Prüfern nur die Arbeitsbereiche", async () => {
    renderApp("/konto", { me: fx.meReviewer(), routes: accountRoutes });
    const nav = await navigation();
    expect(linkNames(nav)).toEqual(["Übersicht", "Posteingang", "Ausprobieren"]);
    expect(nav.queryByRole("link", { name: "Postfächer" })).not.toBeInTheDocument();
    expect(nav.queryByRole("link", { name: "API-Keys" })).not.toBeInTheDocument();
  });

  it("zeigt Admins Einrichten und Verwaltung, mit Platz für Postfächer", async () => {
    renderApp("/konto", { routes: accountRoutes });
    const nav = await navigation();
    const setup = within(nav.getByRole("group", { name: "Einrichten" }));
    expect(setup.getAllByRole("link").map((l) => l.textContent)).toEqual(["Anwendungsfälle", "Postfächer", "Zielsysteme"]);
    expect(setup.getByRole("link", { name: "Postfächer" })).toHaveAttribute("href", "/mailboxes");
    const admin = within(nav.getByRole("group", { name: "Verwaltung" }));
    expect(admin.getAllByRole("link").map((l) => l.textContent)).toEqual(["Mitglieder", "API-Keys", "Protokoll", "Einstellungen"]);
    expect(nav.queryByRole("link", { name: "Mandanten" })).not.toBeInTheDocument();
  });

  it("zeigt Superadmins zusätzlich die Mandanten", async () => {
    renderApp("/konto", { me: fx.meSuperadmin(), routes: accountRoutes });
    const nav = await navigation();
    expect(within(nav.getByRole("group", { name: "RAUM5" })).getByRole("link", { name: "Mandanten" })).toHaveAttribute("href", "/tenants");
  });

  it("zeigt offene Prüfungen am Posteingang an", async () => {
    renderApp("/konto", { routes: { ...accountRoutes, "GET /jobs/overview": { by_status: { needs_review: 3 }, total: 3 } } });
    const nav = await navigation();
    expect(await nav.findByRole("link", { name: "Posteingang, 3 zu prüfen" })).toBeInTheDocument();
  });

  it("markiert die aktuelle Seite und bietet einen Sprunglink zum Inhalt", async () => {
    const { user } = renderApp("/konto", { routes: accountRoutes });
    await navigation();
    expect(screen.getByRole("link", { name: "Zum Inhalt springen" })).toHaveAttribute("href", "#inhalt");
    expect(screen.getByRole("main")).toHaveAttribute("id", "inhalt");
    const menuButton = screen.getByRole("button", { name: /^Konto von/ });
    await user.click(menuButton);
    const menu = await screen.findByRole("menu", { name: "Konto" });
    expect(within(menu).getByRole("menuitem", { name: "Mein Konto" })).toHaveAttribute("aria-current", "page");
  });

  it("öffnet das Kontomenü am Auslöser, führt den Fokus hinein und zurück", async () => {
    const { user } = renderApp("/konto", { routes: accountRoutes });
    await navigation();
    const menuButton = screen.getByRole("button", { name: /^Konto von/ });
    expect(menuButton).toHaveAttribute("aria-haspopup", "menu");
    await user.click(menuButton);
    const menu = await screen.findByRole("menu", { name: "Konto" });
    expect(menuButton).toHaveAttribute("aria-expanded", "true");
    await waitFor(() => expect(within(menu).getByRole("menuitem", { name: "Mein Konto" })).toHaveFocus());
    await user.keyboard("{ArrowDown}");
    expect(within(menu).getByRole("menuitem", { name: "Abmelden" })).toHaveFocus();
    await user.keyboard("{ArrowDown}");
    expect(within(menu).getByRole("menuitem", { name: "Mein Konto" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    expect(menuButton).toHaveFocus();
    expect(menuButton).toHaveAttribute("aria-expanded", "false");
  });

  it("öffnet das Menü auf schmalen Bildschirmen und schließt es mit Escape", async () => {
    const { user } = renderApp("/konto", { routes: accountRoutes });
    await navigation();
    const toggle = screen.getByRole("button", { name: "Menü" });
    expect(toggle).toHaveAttribute("aria-expanded", "false");
    await user.click(toggle);
    expect(toggle).toHaveAttribute("aria-expanded", "true");
    await user.keyboard("{Escape}");
    expect(toggle).toHaveAttribute("aria-expanded", "false");
  });

  it("hat keine erkennbaren Barrieren", async () => {
    renderApp("/konto", { routes: accountRoutes });
    await screen.findByRole("heading", { name: "Mein Konto" });
    await expectNoA11yViolations();
  });
});
