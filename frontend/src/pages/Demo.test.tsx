import { screen, waitFor, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { requests } from "../test/api-mock";
import { fx } from "../test/fixtures";
import { renderApp } from "../test/render";

const uc = fx.useCase();
const job = fx.job();
const routes = {
  "GET /usecases": fx.useCases(),
  "GET /usecases/:id": uc,
  "GET /usecases/:id/samples": fx.samples(),
  "GET /connectors": fx.connectors(),
  "POST /usecases/:id/dry-run": fx.dryRun(),
  "POST /ingest": { job_id: job.id, status: "queued", use_case_version: 2 },
  "GET /jobs/:id": job,
};

describe("Vorführen", () => {
  it("spielt eine Beispielmail durch und schickt sie ins System", async () => {
    const { user } = renderApp(`/demo?usecase=${uc.id}`, { routes });
    const samples = await screen.findByRole("navigation", { name: "Beispielmails" });
    const first = fx.samples()[0];
    await user.click(await within(samples).findByRole("button", { name: new RegExp(first.title) }));
    expect(within(samples).getByRole("button", { name: new RegExp(first.title) })).toHaveAttribute("aria-pressed", "true");
    await user.click(await screen.findByRole("button", { name: "Ins System schicken" }));
    await waitFor(() => expect(requests("POST", "/ingest")).toHaveLength(1));
    expect(requests("POST", "/ingest")[0].body).toMatchObject({ use_case: uc.id, text: first.text });
    expect(await screen.findByText(/Angekommen/)).toBeInTheDocument();
  });

  it("bietet einen Weg zurück", async () => {
    renderApp(`/demo?usecase=${uc.id}`, { routes });
    expect(await screen.findByRole("link", { name: "Vorführung beenden" })).toHaveAttribute("href", "/");
  });
});
