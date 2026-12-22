import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";
import type { Mailbox, ModelInfo } from "../api";
import { fail, mockApi, requests, type ApiRequest, type Routes } from "../test/api-mock";
import { mailFx } from "../test/mail-fixtures";
import Mailboxes from "./Mailboxes";

function setup(routes: Routes = {}) {
  mockApi({
    "GET /mailboxes": mailFx.mailboxes(),
    "GET /usecases": mailFx.useCases(),
    "GET /models": mailFx.models(),
    "GET /mailboxes/options": mailFx.options(),
    ...routes,
  });
  const user = userEvent.setup();
  render(<Mailboxes />);
  return { user };
}

const dialog = () => screen.getByRole("dialog");
const field = (label: RegExp | string) => within(dialog()).getByLabelText(label);

async function openNew(user: ReturnType<typeof userEvent.setup>) {
  await user.click(await screen.findByRole("button", { name: "Neues Postfach" }));
  return dialog();
}

describe("Postfächer", () => {
  it("zeigt Postfächer mit Zugriff, Status und letztem Abruf", async () => {
    const boxes = mailFx.mailboxes();
    boxes[0].last_error = "Verbindung oder Anmeldung am IMAP-Server fehlgeschlagen";
    boxes[1].last_polled_at = "2026-12-20T09:30:00+00:00";
    setup({ "GET /mailboxes": boxes });
    const rows = await screen.findAllByRole("row");
    expect(within(rows[1]).getByText("Nur lesen")).toBeInTheDocument();
    expect(within(rows[1]).getByText("Fehler")).toBeInTheDocument();
    expect(within(rows[1]).getByText(/Anmeldung am IMAP-Server fehlgeschlagen/)).toBeInTheDocument();
    expect(within(rows[2]).getByText("Senden nach Freigabe")).toBeInTheDocument();
    expect(within(rows[2]).getByText("ok")).toBeInTheDocument();
    expect(within(rows[2]).getByText(/IMAP posteo\.de:993, INBOX/)).toBeInTheDocument();
  });

  it("prüft Pflichtfelder, bevor etwas gesendet wird", async () => {
    const { user } = setup();
    await openNew(user);
    await user.click(within(dialog()).getByRole("button", { name: "Speichern" }));
    expect(within(dialog()).getByText("Mindestens 2 Zeichen")).toBeInTheDocument();
    expect(within(dialog()).getByText("Nur ein Hostname, z. B. posteo.de")).toBeInTheDocument();
    expect(within(dialog()).getByText("Benutzername fehlt")).toBeInTheDocument();
    expect(within(dialog()).getByText("Passwort fehlt")).toBeInTheDocument();
    await user.type(field("Server"), "imap.example.org/evil");
    await user.click(within(dialog()).getByRole("button", { name: "Speichern" }));
    expect(within(dialog()).getByText("Nur ein Hostname, z. B. posteo.de")).toBeInTheDocument();
    expect(requests("POST", "/mailboxes")).toHaveLength(0);
  });

  it("füllt mit der Posteo-Vorlage Server und Ports aus und legt nur lesend an", async () => {
    const created = { ...mailFx.mailboxes()[0], id: 9, name: "Posteo privat" };
    const { user } = setup({ "POST /mailboxes": created });
    await openNew(user);
    await user.selectOptions(field("Anbieter-Vorlage"), "posteo");
    expect(field("Server")).toHaveValue("posteo.de");
    expect(field("Port")).toHaveValue(993);
    expect(field("Verschlüsselung")).toHaveValue("ssl");
    expect(within(dialog()).getByText(/vollständige Posteo-Adresse/)).toBeInTheDocument();
    // Mit POP3 wechselt die Vorlage auf Port 995
    await user.click(within(dialog()).getByRole("radio", { name: "POP3" }));
    expect(field("Port")).toHaveValue(995);
    expect(within(dialog()).getByRole("radio", { name: /Entwürfe ablegen/ })).toBeDisabled();
    await user.click(within(dialog()).getByRole("radio", { name: "IMAP" }));
    expect(field("Port")).toHaveValue(993);

    await user.type(field("Name"), "Posteo privat");
    await user.type(field("Benutzername"), "ich@posteo.de");
    await user.type(field(/^Passwort/), "geheim-123");
    await user.click(within(dialog()).getByRole("button", { name: "Speichern" }));

    const [request] = requests("POST", "/mailboxes");
    expect(request.body).toMatchObject({
      name: "Posteo privat", protocol: "imap", host: "posteo.de", port: 993, tls_mode: "ssl",
      username: "ich@posteo.de", password: "geheim-123", folder: "INBOX", access_mode: "read_only",
      initial_sync_days: 7, max_messages_per_poll: 50, max_message_bytes: 10_000_000,
    });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
  });

  it("erklärt die Zugriffsmodi und verlangt für Senden SMTP und Absender", async () => {
    const { user } = setup();
    await openNew(user);
    expect(within(dialog()).getByText(/verändert nichts im Postfach/)).toBeInTheDocument();
    expect(within(dialog()).getByText(/Entwurfsordner des Postfachs/)).toBeInTheDocument();
    expect(within(dialog()).getByText(/Automatisch wird nie gesendet/)).toBeInTheDocument();
    expect(within(dialog()).queryByLabelText("SMTP-Server")).not.toBeInTheDocument();

    await user.click(within(dialog()).getByRole("radio", { name: /Senden nach Freigabe/ }));
    expect(field("SMTP-Server")).toBeInTheDocument();
    expect(field("Ordner für Entwürfe")).toBeInTheDocument();
    await user.click(within(dialog()).getByRole("button", { name: "Speichern" }));
    expect(within(dialog()).getByText("SMTP-Server fehlt")).toBeInTheDocument();
    expect(within(dialog()).getByText("Gültige Absenderadresse nötig")).toBeInTheDocument();
    expect(requests("POST", "/mailboxes")).toHaveLength(0);
  });

  it("bietet nur die in dieser Installation freigeschalteten Zugriffsmodi an", async () => {
    const { user } = setup({ "GET /mailboxes/options": { access_modes: ["read_only"] } });
    await openNew(user);
    expect(within(dialog()).getByRole("radio", { name: /Nur lesen/ })).toBeChecked();
    expect(within(dialog()).getByRole("radio", { name: /Entwürfe ablegen/ })).toBeDisabled();
    expect(within(dialog()).getByRole("radio", { name: /Senden nach Freigabe/ })).toBeDisabled();
    expect(within(dialog()).getAllByText("in dieser Installation nicht freigeschaltet")).toHaveLength(2);
  });

  it("füllt das Passwort beim Bearbeiten nie vor und schickt es nur, wenn neu eingegeben", async () => {
    const box = mailFx.mailboxes()[1];
    const { user } = setup({ "PATCH /mailboxes/:id": (req: ApiRequest) => ({ ...box, ...(req.body as Partial<Mailbox>) }) });
    const rows = await screen.findAllByRole("row");
    await user.click(within(rows[2]).getByRole("button", { name: "Bearbeiten" }));
    const password = field(/^Passwort/);
    expect(password).toHaveAttribute("type", "password");
    expect(password).toHaveValue("");
    expect(password).toHaveAttribute("placeholder", expect.stringContaining("gesetzt"));
    expect(field("SMTP-Server")).toHaveValue("posteo.de");
    await user.clear(field("Name"));
    await user.type(field("Name"), "Posteo geändert");
    await user.click(within(dialog()).getByRole("button", { name: "Speichern" }));

    const [request] = requests("PATCH", `/mailboxes/${box.id}`);
    expect(request.body).toMatchObject({ name: "Posteo geändert", access_mode: "send_with_approval", from_email: "ich@posteo.de" });
    expect(request.body).not.toHaveProperty("password");
    expect(request.body).not.toHaveProperty("smtp_password");
    expect(JSON.stringify(mailFx.mailboxes())).not.toMatch(/"password"/);
  });

  it("warnt bei einem Modell, das außerhalb der EU verarbeitet", async () => {
    const deepseek: ModelInfo = {
      ...mailFx.models()[0], model_id: "deepseek-flash", display_name: "DeepSeek V4.1 Flash (API, Server in China – nur Testdaten)",
      provider: "openai_compatible", is_default: false, experimental: true, data_location: "cn", third_country: true,
    };
    const { user } = setup({ "GET /models": [...mailFx.models(), deepseek] });
    await openNew(user);
    expect(within(dialog()).getByRole("option", { name: /DeepSeek.*China \(Drittland\)/ })).toBeInTheDocument();
    expect(within(dialog()).queryByText(/außerhalb der EU/)).not.toBeInTheDocument();
    await user.selectOptions(field("Modell"), "deepseek-flash");
    expect(within(dialog()).getByText(/außerhalb der EU/)).toBeInTheDocument();
  });

  it("testet die Verbindung und zeigt Ordner und SMTP-Ergebnis", async () => {
    const { user } = setup({ "POST /mailboxes/:id/test": mailFx.testOk() });
    const rows = await screen.findAllByRole("row");
    await user.click(within(rows[2]).getByRole("button", { name: "Verbindung testen" }));
    expect(await screen.findByText(/Anmeldung erfolgreich, nur lesend geprüft/)).toBeInTheDocument();
    expect(within(dialog()).getByText(/enthält 1 Nachrichten/)).toBeInTheDocument();
    expect(within(dialog()).getByText("SMTP-Anmeldung erfolgreich (nichts gesendet).")).toBeInTheDocument();
    expect(within(dialog()).getAllByText("Drafts").length).toBeGreaterThan(0);
    expect(requests("POST", "/mailboxes/2/test")).toHaveLength(1);
  });

  it("zeigt einen fehlgeschlagenen Test ohne technische Details", async () => {
    const { user } = setup({ "POST /mailboxes/:id/test": mailFx.testFailed() });
    const rows = await screen.findAllByRole("row");
    await user.click(within(rows[1]).getByRole("button", { name: "Verbindung testen" }));
    expect(await screen.findByText("Verbindung fehlgeschlagen: Verbindung oder Anmeldung am IMAP-Server fehlgeschlagen")).toBeInTheDocument();
  });

  it("meldet ein abgelehntes Speichern (z. B. Ziel nicht erlaubt)", async () => {
    const { user } = setup({ "POST /mailboxes": fail(422, { code: "host_not_allowed", message: "Interne Adressen sind nicht erlaubt" }) });
    await openNew(user);
    await user.type(field("Name"), "Intern");
    await user.type(field("Server"), "mail.intern.example");
    await user.type(field("Benutzername"), "ich");
    await user.type(field(/^Passwort/), "geheim");
    await user.click(within(dialog()).getByRole("button", { name: "Speichern" }));
    expect(await within(dialog()).findByText(/Interne Adressen sind nicht erlaubt/)).toBeInTheDocument();
  });

  it("löscht erst nach Bestätigung", async () => {
    const confirm = vi.spyOn(window, "confirm").mockReturnValueOnce(false).mockReturnValueOnce(true);
    const { user } = setup({ "DELETE /mailboxes/:id": undefined });
    const rows = await screen.findAllByRole("row");
    await user.click(within(rows[1]).getByRole("button", { name: "Löschen" }));
    expect(requests("DELETE", "/mailboxes/1")).toHaveLength(0);
    await user.click(within(rows[1]).getByRole("button", { name: "Löschen" }));
    expect(confirm).toHaveBeenCalledTimes(2);
    expect(requests("DELETE", "/mailboxes/1")).toHaveLength(1);
  });
});
