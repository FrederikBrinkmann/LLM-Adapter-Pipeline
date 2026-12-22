import { act, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { ConfirmProvider, CopyButton, Field, LoadMore, Modal, PageHead, Tabs, ToastProvider, useConfirm, useToast } from "./ui";

function ConfirmProbe({ requireText }: { requireText?: string }) {
  const confirm = useConfirm();
  const [answer, setAnswer] = useState("offen");
  return (
    <>
      <button onClick={async () => setAnswer(String(await confirm({ title: "Wirklich löschen?", confirmLabel: "Löschen", danger: true, requireText })))}>Löschen</button>
      <output>{answer}</output>
    </>
  );
}

describe("Modal", () => {
  it("führt den Fokus hinein, hält ihn dort und gibt ihn zurück", async () => {
    const user = userEvent.setup();
    function Host() {
      const [open, setOpen] = useState(false);
      return (
        <>
          <button onClick={() => setOpen(true)}>Öffnen</button>
          {open && <Modal title="Titel" onClose={() => setOpen(false)}><input aria-label="Erstes" /><button>Letztes</button></Modal>}
        </>
      );
    }
    render(<Host />);
    await user.click(screen.getByRole("button", { name: "Öffnen" }));
    const dialog = screen.getByRole("dialog", { name: "Titel" });
    expect(dialog).toHaveAttribute("aria-modal", "true");
    expect(within(dialog).getByRole("textbox", { name: "Erstes" })).toHaveFocus();
    await user.tab();
    expect(within(dialog).getByRole("button", { name: "Letztes" })).toHaveFocus();
    await user.tab();
    expect(within(dialog).getByRole("button", { name: "Schließen" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Öffnen" })).toHaveFocus();
  });
});

describe("Bestätigungsdialog", () => {
  it("liefert true nur nach Bestätigung, Escape bricht ab", async () => {
    const user = userEvent.setup();
    render(<ConfirmProvider><ConfirmProbe /></ConfirmProvider>);
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    expect(screen.getByRole("dialog", { name: "Wirklich löschen?" })).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Abbrechen" })).toHaveFocus();
    await user.keyboard("{Escape}");
    expect(screen.getByRole("status")).toHaveTextContent("false");
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    await user.click(within(screen.getByRole("dialog")).getByRole("button", { name: "Löschen" }));
    expect(screen.getByRole("status")).toHaveTextContent("true");
  });

  it("verlangt bei Unumkehrbarem das eingetippte Wort", async () => {
    const user = userEvent.setup();
    render(<ConfirmProvider><ConfirmProbe requireText="demo" /></ConfirmProvider>);
    await user.click(screen.getByRole("button", { name: "Löschen" }));
    const dialog = screen.getByRole("dialog");
    const input = within(dialog).getByRole("textbox", { name: "Zum Bestätigen demo eingeben" });
    expect(input).toHaveFocus();
    await user.type(input, "dem");
    await user.click(within(dialog).getByRole("button", { name: "Löschen" }));
    expect(input).toHaveAccessibleDescription("Bitte „demo“ genau so eingeben.");
    expect(screen.getByRole("status")).toHaveTextContent("offen");
    await user.type(input, "o{Enter}");
    expect(screen.getByRole("status")).toHaveTextContent("true");
  });
});

describe("Meldungen", () => {
  it("sagt Meldungen an und blendet sie nach einigen Sekunden aus", async () => {
    vi.useFakeTimers();
    function Probe() {
      const toast = useToast();
      return <button onClick={() => toast("Gespeichert.")}>Speichern</button>;
    }
    render(<ToastProvider><Probe /></ToastProvider>);
    act(() => screen.getByRole("button", { name: "Speichern" }).click());
    const region = screen.getByRole("status");
    expect(region).toHaveAttribute("aria-live", "polite");
    expect(region).toHaveTextContent("Gespeichert.");
    act(() => vi.advanceTimersByTime(5000));
    expect(region).not.toHaveTextContent("Gespeichert.");
    vi.useRealTimers();
  });
});

describe("Formularbausteine", () => {
  it("verknüpft Feld, Hinweis und Fehler", () => {
    render(<Field label="Name" hint="Wie es heißt" error="Bitte ausfüllen"><input /></Field>);
    const input = screen.getByRole("textbox", { name: "Name" });
    expect(input).toHaveAttribute("aria-invalid", "true");
    expect(input).toHaveAccessibleDescription("Wie es heißt Bitte ausfüllen");
  });

  it("kopiert und sagt es an", async () => {
    const user = userEvent.setup();
    render(<CopyButton value="geheim" />);
    await user.click(screen.getByRole("button", { name: "Kopieren" }));
    expect(await navigator.clipboard.readText()).toBe("geheim");
    expect(screen.getByRole("status")).toHaveTextContent("In die Zwischenablage kopiert");
  });

  it("zeigt Anzahl und lädt weitere", async () => {
    const user = userEvent.setup();
    const more = vi.fn();
    render(<LoadMore shown={50} hasMore onMore={more} />);
    expect(screen.getByText("50 Einträge angezeigt")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Weitere laden" }));
    expect(more).toHaveBeenCalledOnce();
  });
});

describe("Reiter und Seitenkopf", () => {
  it("wechselt Reiter mit den Pfeiltasten", async () => {
    const user = userEvent.setup();
    function Host() {
      const [v, setV] = useState<"a" | "b">("a");
      return <Tabs label="Ansicht" value={v} onChange={setV} items={[{ key: "a", label: "Eins" }, { key: "b", label: "Zwei" }]} />;
    }
    render(<Host />);
    await user.click(screen.getByRole("tab", { name: "Eins" }));
    await user.keyboard("{ArrowRight}");
    expect(screen.getByRole("tab", { name: "Zwei" })).toHaveAttribute("aria-selected", "true");
    expect(screen.getByRole("tab", { name: "Zwei" })).toHaveFocus();
  });

  it("setzt den Titel des Tabs", async () => {
    render(<PageHead title="Protokoll" />);
    await waitFor(() => expect(document.title).toBe("Protokoll · Inbound Lab"));
  });
});
