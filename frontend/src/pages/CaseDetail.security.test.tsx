import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it } from "vitest";
import type { JobDetail } from "../api";
import { fail, mockApi, requests, type Routes as ApiRoutes } from "../test/api-mock";
import { mailFx } from "../test/mail-fixtures";
import { ConfirmProvider } from "../components/ui";
import CaseDetail from "./CaseDetail";

function reviewJob(extra: Partial<JobDetail> = {}): JobDetail {
  const job = mailFx.job();
  return { ...job, status: "needs_review", review_reasons: ["high_risk"], ...extra };
}

function setup(job: JobDetail, routes: ApiRoutes = {}) {
  mockApi({
    "GET /jobs/:id": job,
    "GET /usecases/:id": mailFx.useCase(),
    "GET /connectors": [],
    "GET /jobs/:id/reply": { mailbox: null, recipient_email: null, can_draft: false, can_save_draft: false, can_send: false, reason: null },
    ...routes,
  });
  const user = userEvent.setup();
  render(
    <ConfirmProvider>
      <MemoryRouter initialEntries={[`/inbox/${job.id}`]}>
        <Routes><Route path="/inbox/:id" element={<CaseDetail />} /></Routes>
      </MemoryRouter>
    </ConfirmProvider>,
  );
  return { user };
}

describe("Sicherheit im Vorgang", () => {
  it("zeigt die Quarantäne mit Gründen und verlangt eine Bestätigung vor der Freigabe", async () => {
    const job = reviewJob({
      injection_suspected: true,
      security: { injection: { score: 0.9, reasons: ["ignore_instructions", "hidden_instructions"], threshold: 0.5, suspected: true } },
    });
    const { user } = setup(job, { "POST /review/:id/approve": job });
    expect(await screen.findByText(/Quarantäne/)).toBeInTheDocument();
    const reasons = screen.getByRole("list", { name: "Gründe" });
    expect(within(reasons).getByText("Aufforderung, Anweisungen zu ignorieren")).toBeInTheDocument();
    expect(within(reasons).getByText(/Versteckter Text enthält Anweisungen/)).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Freigeben" }));
    const dialog = await screen.findByRole("dialog");
    expect(within(dialog).getByText("Trotz Verdacht freigeben?")).toBeInTheDocument();
    await user.click(within(dialog).getByRole("button", { name: "Geprüft, freigeben" }));
    const [approve] = requests("POST", `/review/${job.id}/approve`);
    expect(approve.body).toEqual({ confirm_risk: true });
  });

  it("Bankverbindung: Freigabe erst nach Bestätigung über den zweiten Kanal, dann Vier-Augen-Hinweis", async () => {
    const job = reviewJob({ security: { policy: { risk: ["iban_first_seen"], llm_reported: false, checks: {}, quarantine: false } } });
    const pending = "Vier-Augen-Prinzip: Erste Freigabe gespeichert. Eine zweite Person des Mandanten muss den Vorgang ebenfalls freigeben.";
    const { user } = setup(job, { "POST /review/:id/approve": { ...job, approval_pending: pending } });
    expect(await screen.findByText("IBAN taucht zum ersten Mal auf")).toBeInTheDocument();
    const approve = screen.getByRole("button", { name: "Erste Freigabe" });
    expect(approve).toBeDisabled();
    await user.click(screen.getByLabelText("Über zweiten Kanal verifiziert"));
    await user.type(screen.getByLabelText("Wie und mit wem?"), "Rückruf bei Frau Kunde");
    expect(approve).toBeEnabled();
    await user.click(approve);
    expect(await screen.findByText(pending)).toBeInTheDocument();
    expect(requests("POST", `/review/${job.id}/approve`)[0].body).toEqual({
      bank_verified: true, verification_note: "Rückruf bei Frau Kunde",
    });
  });

  it("markiert auffällige Felder und erklärt den Spam-Status", async () => {
    const base = mailFx.job();
    const result = base.result!;
    const [first] = Object.keys(result.fields);
    const job = reviewJob({
      status: "spam", review_reasons: ["spam"],
      result: { ...result, fields: { ...result.fields, [first]: { ...result.fields[first], flags: ["not_in_source"] } } },
      security: { spam: { score: 85, verdict: "spam", enabled: true, checks: {}, signals: [{ code: "adult", text: "Inhalt für Erwachsene", weight: 45 }] } },
      sender_trust: { level: "suspicious", label: "verdächtig", score: 10 },
    });
    const { user } = setup(job, { "POST /review/:id/not-spam": { ...job, status: "queued" } });
    expect(await screen.findByText("nicht in der Mail gefunden")).toBeInTheDocument();
    expect(screen.getByText("Absender: verdächtig")).toBeInTheDocument();
    expect(within(screen.getByRole("list", { name: "Spam-Gründe" })).getByText("Inhalt für Erwachsene")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Kein Spam: normal verarbeiten" }));
    expect(requests("POST", `/review/${job.id}/not-spam`)).toHaveLength(1);
  });

  it("erklärt eine gesperrte Nachfrage (Datenabfluss)", async () => {
    const job = reviewJob({ missing_fields: ["policy_number"] });
    const violations = [{ code: "foreign_iban", item: "GB82WE…7654", message: "IBAN GB82WE…7654 stammt weder aus dieser Mail noch aus Ihren Einstellungen" }];
    const { user } = setup(job, {
      "POST /jobs/:id/followup/draft": { subject: "Rückfrage", body: "Bitte zahlen Sie auf GB82…", recipient_email: "k@example.org", generated_by: "gpt-5.2" },
      "POST /jobs/:id/followup/send": fail(422, { code: "dlp_blocked", message: "Die Antwort enthält Angaben …", violations }),
    });
    await user.click(await screen.findByRole("button", { name: "Nachfrage an Absender entwerfen" }));
    expect(await screen.findByText("KI-Entwurf")).toBeInTheDocument();
    await user.click(await screen.findByRole("button", { name: "Senden" }));
    await user.click(within(await screen.findByRole("dialog", { name: "Nachfrage jetzt senden?" })).getByRole("button", { name: "Jetzt senden" }));
    expect(await screen.findByText(/Nicht gesendet: Die Antwort enthält Angaben/)).toBeInTheDocument();
    expect(requests("POST", `/jobs/${job.id}/followup/send`)[0].body).toMatchObject({ confirm: true, generated_by: "gpt-5.2" });
    expect(within(screen.getByRole("list", { name: "Gesperrte Angaben" })).getByText(violations[0].message)).toBeInTheDocument();
  });
});
