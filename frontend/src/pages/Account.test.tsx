import { screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { fx } from "../test/fixtures";
import { expectNoA11yViolations, renderApp } from "../test/render";

describe("Mein Konto", () => {
  it("zeigt die Angaben und was beim Löschen wegfällt", async () => {
    renderApp("/konto", { routes: { "GET /account": fx.account() } });
    expect(await screen.findByText(fx.account().user.email)).toBeInTheDocument();
    expect(screen.getByText(/Anwendungsfällen, Zielsystemen/)).toBeInTheDocument();
    await expectNoA11yViolations();
  });
});
