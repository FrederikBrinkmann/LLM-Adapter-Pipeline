import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { AccessMode, ReplyOptions } from "../api";
import { fail, mockApi, requests, type Routes as ApiRoutes } from "../test/api-mock";
import { mailFx, optionsFor } from "../test/mail-fixtures";
import CaseDetail from "./CaseDetail";

const job = mailFx.job();
const replyPath = `/jobs/${job.id}/reply`;

function setup(options: ReplyOptions | null, routes: ApiRoutes = {}, source = "mail") {
  mockApi({
    "GET /jobs/:id": { ...mailFx.job(), source },
    "GET /usecases/:id": mailFx.useCase(),
    "GET /connectors": [],
    ...(options ? { "GET /jobs/:id/reply": options } : {}),
    "POST /jobs/:id/reply/draft": mailFx.replyDraft(),
    ...routes,
  });
  const user = userEvent.setup();
  render(
    <MemoryRouter initialEntries={[`/inbox/${job.id}`]}>
      <Routes><Route path="/inbox/:id" element={<CaseDetail />} /></Routes>
    </MemoryRouter>,
  );
  return { user };
}

async function openDraft(mode: AccessMode, routes: ApiRoutes = {}) {
  const { user } = setup(optionsFor(mode), routes);
  await user.click(await screen.findByRole("button", { name: "Antwort entwerfen" }));
  const dialog = await screen.findByRole("dialog", { name: undefined });
  return { user, dialog };
}

describe("Antwort auf eine Mail", () => {
  it("bietet ohne Postfach keine Antwort an", async () => {
    setup(null, {}, "api");
    expect(await screen.findByRole("heading", { level: 1 })).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Antwort entwerfen" })).not.toBeInTheDocument();
    expect(requests("GET", replyPath)).toHaveLength(0);
  });

  it("nur lesend: Entwurf bearbeiten und kopieren, aber weder ablegen noch senden", async () => {
    const { user, dialog } = await openDraft("read_only");
    expect(requests("POST", `${replyPath}/draft`)).toHaveLength(1);
    const text = within(dialog).getByLabelText("Text");
    expect(text).toHaveValue(mailFx.replyDraft().body);
    await user.clear(text);
    await user.type(text, "Eigener Text");
    expect(text).toHaveValue("Eigener Text");
    expect(within(dialog).getByLabelText(/^An/)).toHaveValue("kundin@example.org");
    expect(within(dialog).getByLabelText(/^An/)).toHaveAttribute("readonly");
    expect(within(dialog).getByText(/nur lesend verbunden/)).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Text kopieren" })).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /Entwurf ins Postfach/ })).not.toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /Senden/ })).not.toBeInTheDocument();
  });

  it("Entwürfe: bearbeiteter Text landet im Entwurfsordner, Senden gibt es nicht", async () => {
    const { user, dialog } = await openDraft("drafts", { "POST /jobs/:id/reply/save-draft": mailFx.saved() });
    expect(within(dialog).queryByRole("button", { name: /Senden/ })).not.toBeInTheDocument();
    const subject = within(dialog).getByLabelText("Betreff");
    await user.clear(subject);
    await user.type(subject, "Re: Ihre Anfrage");
    await user.clear(within(dialog).getByLabelText("Text"));
    await user.type(within(dialog).getByLabelText("Text"), "Geprüfte Antwort");
    await user.click(within(dialog).getByRole("button", { name: "Als Entwurf ins Postfach legen" }));
    expect(await within(dialog).findByText(/Entwurf im Ordner „Drafts“ abgelegt/)).toBeInTheDocument();
    const [request] = requests("POST", `${replyPath}/save-draft`);
    expect(request.body).toEqual({ recipient_email: "kundin@example.org", subject: "Re: Ihre Anfrage", body: "Geprüfte Antwort",
                                generated_by: mailFx.replyDraft().generated_by });
    expect(requests("POST", `${replyPath}/send`)).toHaveLength(0);
  });

  it("Senden nach Freigabe: erst nach Bestätigung, nur an den Absender", async () => {
    const { user, dialog } = await openDraft("send_with_approval", { "POST /jobs/:id/reply/send": mailFx.sent() });
    expect(within(dialog).getByRole("button", { name: "Als Entwurf ins Postfach legen" })).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Senden …" }));
    const confirm = within(dialog).getByRole("alertdialog", { name: "Versand bestätigen" });
    expect(within(confirm).getByText(/an kundin@example\.org senden/)).toBeInTheDocument();
    expect(requests("POST", `${replyPath}/send`)).toHaveLength(0);

    // Abbrechen sendet nichts
    await user.click(within(confirm).getByRole("button", { name: "Abbrechen" }));
    expect(requests("POST", `${replyPath}/send`)).toHaveLength(0);

    await user.click(within(dialog).getByRole("button", { name: "Senden …" }));
    await user.click(within(dialog).getByRole("button", { name: "Ja, jetzt senden" }));
    expect(await within(dialog).findByText("Gesendet. Kopie im Ordner „Sent“.")).toBeInTheDocument();
    const [request] = requests("POST", `${replyPath}/send`);
    expect(request.body).toMatchObject({ recipient_email: "kundin@example.org", confirm: true });
    // Nach dem Versand kein zweites Senden
    expect(within(dialog).queryByRole("button", { name: "Senden …" })).not.toBeInTheDocument();
    expect(within(dialog).getByLabelText("Text")).toBeDisabled();
  });

  it("zeigt einen Fehler beim Versand ohne Details des Servers", async () => {
    const { user, dialog } = await openDraft("send_with_approval", {
      "POST /jobs/:id/reply/send": fail(502, { code: "mail_failed", message: "Versand über den SMTP-Server fehlgeschlagen" }),
    });
    await user.click(within(dialog).getByRole("button", { name: "Senden …" }));
    await user.click(within(dialog).getByRole("button", { name: "Ja, jetzt senden" }));
    expect(await within(dialog).findByText("Versand über den SMTP-Server fehlgeschlagen")).toBeInTheDocument();
    expect(within(dialog).getByRole("button", { name: "Senden …" })).toBeInTheDocument();
  });

  it("ohne Absenderadresse kein Senden", async () => {
    const options = { ...optionsFor("send_with_approval"), recipient_email: null, can_send: false,
                      reason: "Der Vorgang hat keine verwendbare Absenderadresse" };
    const { user } = setup(options, { "POST /jobs/:id/reply/draft": { ...mailFx.replyDraft(), recipient_email: null } });
    await user.click(await screen.findByRole("button", { name: "Antwort entwerfen" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Der Vorgang hat keine verwendbare Absenderadresse")).toBeInTheDocument();
    expect(within(dialog).queryByRole("button", { name: /Senden/ })).not.toBeInTheDocument();
  });
});
