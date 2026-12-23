import { act, fireEvent, render, screen } from "@testing-library/react";
import { useState } from "react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  AsyncButton, CROSSFADE_MS, InfoTip, MENU_EXIT_MS, Popover, ERROR_MS, LoadRegion, SKELETON_DELAY_MS, SKELETON_MIN_MS, SUCCESS_MS, computeOrigin,
  dialogOrigin, prefersReducedMotion, useDelayedFlag,
} from "./motion";
import { useAction } from "./ui";

function deferred<T = void>() {
  let resolve!: (v: T) => void, reject!: (e: unknown) => void;
  const promise = new Promise<T>((res, rej) => { resolve = res; reject = rej; });
  return { promise, resolve, reject };
}

const flush = () => act(async () => { await Promise.resolve(); });

describe("AsyncButton", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  it("zeigt Fortschritt, dann Erfolg, sagt beides an und kehrt zurück", async () => {
    const job = deferred();
    const onClick = vi.fn(() => job.promise);
    render(<AsyncButton onClick={onClick} pendingLabel="Wird getestet …" successLabel="Verbindung steht">Verbindung testen</AsyncButton>);
    const button = screen.getByRole("button", { name: "Verbindung testen" });
    fireEvent.click(button);
    expect(button).toHaveAttribute("aria-busy", "true");
    expect(button).toHaveAccessibleName("Wird getestet …");
    expect(button).not.toBeDisabled(); // bleibt fokussierbar
    expect(screen.getByRole("status")).toHaveTextContent("Wird getestet …");
    await act(async () => { job.resolve(); await job.promise; });
    expect(button).toHaveAttribute("data-state", "success");
    expect(button).toHaveAccessibleName("Verbindung steht");
    expect(screen.getByRole("status")).toHaveTextContent("Verbindung steht");
    act(() => { vi.advanceTimersByTime(SUCCESS_MS); });
    expect(button).toHaveAttribute("data-state", "idle");
    expect(button).toHaveAccessibleName("Verbindung testen");
  });

  it("ignoriert weitere Klicks, solange die Aktion läuft", async () => {
    const job = deferred();
    const onClick = vi.fn(() => job.promise);
    render(<AsyncButton onClick={onClick}>Speichern</AsyncButton>);
    const button = screen.getByRole("button");
    fireEvent.click(button);
    fireEvent.click(button);
    fireEvent.click(button);
    expect(onClick).toHaveBeenCalledTimes(1);
    expect(button).toHaveAttribute("aria-disabled", "true");
    await act(async () => { job.resolve(); await job.promise; });
  });

  it("zeigt einen Fehler an und kehrt danach zurück", async () => {
    render(<AsyncButton onClick={() => Promise.reject(new Error("kaputt"))} errorLabel="Nicht gespeichert">Speichern</AsyncButton>);
    const button = screen.getByRole("button");
    fireEvent.click(button);
    await flush();
    await flush();
    expect(button).toHaveAttribute("data-state", "error");
    expect(screen.getByRole("status")).toHaveTextContent("Nicht gespeichert");
    act(() => { vi.advanceTimersByTime(ERROR_MS); });
    expect(button).toHaveAttribute("data-state", "idle");
  });

  it("liest Erfolg, Fehler und Abbruch aus useAction", async () => {
    let answer: "ok" | "fail" | "cancel" = "ok";
    function Page() {
      const action = useAction();
      const save = async () => {
        if (answer === "cancel") return; // z. B. Bestätigung verneint: keine Anfrage
        await action.run(async () => { if (answer === "fail") throw new Error("Server sagt nein"); });
      };
      return <><AsyncButton action={action} onClick={save} successLabel="Gespeichert">Speichern</AsyncButton>
        <button disabled={action.busy}>Anderes</button>{action.error && <p>{action.error}</p>}</>;
    }
    render(<Page />);
    const button = screen.getByRole("button", { name: "Speichern" });
    fireEvent.click(button);
    await flush(); await flush();
    expect(button).toHaveAttribute("data-state", "success");
    act(() => { vi.advanceTimersByTime(SUCCESS_MS); });

    answer = "fail";
    fireEvent.click(button);
    await flush(); await flush();
    expect(button).toHaveAttribute("data-state", "error");
    expect(screen.getByText("Server sagt nein")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(ERROR_MS); });

    answer = "cancel";
    fireEvent.click(button);
    await flush(); await flush();
    expect(button).toHaveAttribute("data-state", "idle");
  });

  it("wird gesperrt, während eine andere Aktion derselben Seite läuft", async () => {
    const job = deferred();
    function Page() {
      const action = useAction();
      return <><AsyncButton action={action} onClick={() => action.run(() => job.promise)}>Freigeben</AsyncButton>
        <AsyncButton action={action} onClick={() => action.run(async () => undefined)}>Ablehnen</AsyncButton></>;
    }
    render(<Page />);
    fireEvent.click(screen.getByRole("button", { name: "Freigeben" }));
    await flush();
    const other = screen.getByRole("button", { name: "Ablehnen" });
    expect(other).toHaveAttribute("aria-disabled", "true");
    await act(async () => { job.resolve(); await job.promise; });
    expect(other).not.toHaveAttribute("aria-disabled");
  });
});

describe("Ladeplatzhalter", () => {
  beforeEach(() => { vi.useFakeTimers(); });
  afterEach(() => { vi.useRealTimers(); });

  function Flag({ active }: { active: boolean }) {
    return <span>{useDelayedFlag(active) ? "sichtbar" : "verborgen"}</span>;
  }

  it("erscheint erst nach der Verzögerung und bleibt die Mindestzeit", () => {
    const { rerender } = render(<Flag active />);
    act(() => { vi.advanceTimersByTime(SKELETON_DELAY_MS - 1); });
    expect(screen.getByText("verborgen")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(1); });
    expect(screen.getByText("sichtbar")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(50); });
    rerender(<Flag active={false} />);
    expect(screen.getByText("sichtbar")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(SKELETON_MIN_MS - 50 - 1); });
    expect(screen.getByText("sichtbar")).toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(1); });
    expect(screen.getByText("verborgen")).toBeInTheDocument();
  });

  it("blitzt bei schnellen Antworten gar nicht auf", () => {
    const { rerender } = render(<Flag active />);
    act(() => { vi.advanceTimersByTime(SKELETON_DELAY_MS - 20); });
    rerender(<Flag active={false} />);
    act(() => { vi.advanceTimersByTime(1000); });
    expect(screen.getByText("verborgen")).toBeInTheDocument();
  });

  function Region() {
    const [data, setData] = useState<string[] | null>(null);
    return <>
      <button onClick={() => setData(["Rechnung 0942"])}>laden</button>
      <LoadRegion data={data} label="Vorgänge" skeleton={<div data-testid="skeleton" />}>{(rows) => <ul>{rows.map((r) => <li key={r}>{r}</li>)}</ul>}</LoadRegion>
    </>;
  }

  it("markiert den Bereich als beschäftigt und übergibt an den Inhalt", () => {
    const { container } = render(<Region />);
    const region = container.querySelector(".load-region")!;
    expect(region).toHaveAttribute("aria-busy", "true");
    expect(screen.getByRole("status")).toHaveTextContent("Vorgänge wird geladen");
    expect(screen.queryByTestId("skeleton")).not.toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(SKELETON_DELAY_MS); });
    expect(screen.getByTestId("skeleton")).toBeInTheDocument();
    fireEvent.click(screen.getByText("laden"));
    // Mindestzeit des Platzhalters
    expect(screen.queryByText("Rechnung 0942")).not.toBeInTheDocument();
    act(() => { vi.advanceTimersByTime(SKELETON_MIN_MS); });
    expect(screen.getByText("Rechnung 0942")).toBeInTheDocument();
    expect(region).toHaveAttribute("aria-busy", "false");
    // Bewegung reduziert (Testumgebung): kein Überblenden, der Platzhalter ist sofort weg
    expect(screen.queryByTestId("skeleton")).not.toBeInTheDocument();
  });

  it("blendet ohne reduzierte Bewegung kurz über", () => {
    const original = window.matchMedia;
    window.matchMedia = ((q: string) => ({ ...original(q), matches: false })) as typeof window.matchMedia;
    try {
      expect(prefersReducedMotion()).toBe(false);
      render(<Region />);
      act(() => { vi.advanceTimersByTime(SKELETON_DELAY_MS + SKELETON_MIN_MS); });
      fireEvent.click(screen.getByText("laden"));
      expect(screen.getByText("Rechnung 0942")).toBeInTheDocument();
      expect(screen.getByTestId("skeleton")).toBeInTheDocument(); // beide übereinander
      act(() => { vi.advanceTimersByTime(CROSSFADE_MS); });
      expect(screen.queryByTestId("skeleton")).not.toBeInTheDocument();
    } finally {
      window.matchMedia = original;
    }
  });
});

describe("computeOrigin", () => {
  const viewport = { width: 1000, height: 800 };
  const size = { width: 200, height: 120 };

  it("legt das Menü unter den Auslöser und lässt es aus dessen Mitte wachsen", () => {
    const o = computeOrigin({ top: 100, left: 300, width: 80, height: 30 }, size, viewport, "bottom-start");
    expect(o).toMatchObject({ placement: "bottom-start", top: 136, left: 300, originX: 40, originY: 0 });
    expect(o.transformOrigin).toBe("40px 0px");
  });

  it("klappt am unteren Rand nach oben und dreht den Ursprung mit", () => {
    const o = computeOrigin({ top: 740, left: 300, width: 80, height: 30 }, size, viewport, "bottom-start");
    expect(o.placement).toBe("top-start");
    expect(o.top).toBe(740 - 6 - 120);
    expect(o.originY).toBe(120);
  });

  it("klappt am oberen Rand nach unten", () => {
    const o = computeOrigin({ top: 20, left: 300, width: 80, height: 30 }, size, viewport, "top-start");
    expect(o.placement).toBe("bottom-start");
    expect(o.originY).toBe(0);
  });

  it("richtet sich am rechten Rand an der anderen Kante aus", () => {
    const o = computeOrigin({ top: 100, left: 900, width: 80, height: 30 }, size, viewport, "bottom-start");
    expect(o.placement).toBe("bottom-end");
    expect(o.left).toBe(900 + 80 - 200);
    expect(o.originX).toBe(160); // Mitte des Auslösers, vom Menü aus gesehen
  });

  it("bleibt im Fenster, wenn keine Seite passt", () => {
    const o = computeOrigin({ top: 100, left: 2, width: 20, height: 20 }, { width: 400, height: 100 }, { width: 380, height: 800 }, "bottom-end");
    expect(o.left).toBeGreaterThanOrEqual(8);
    expect(o.originX).toBeGreaterThanOrEqual(0);
  });

  it("dialogOrigin zeigt vom Dialog auf die Mitte des Auslösers", () => {
    expect(dialogOrigin({ top: 700, left: 100, width: 100, height: 40 }, { top: 200, left: 300, width: 500, height: 300 })).toBe("-150px 520px");
    expect(dialogOrigin(null, { top: 0, left: 0, width: 10, height: 10 })).toBe("50% 50%");
  });
});

describe("Popover und InfoTip", () => {
  it("öffnet die Erklärung am Auslöser, nimmt den Fokus auf und gibt ihn zurück", async () => {
    render(<p>DKIM <InfoTip term="DKIM">Digitale Unterschrift des Mailservers.</InfoTip></p>);
    const trigger = screen.getByRole("button", { name: "Was heißt DKIM?" });
    expect(trigger).toHaveAttribute("aria-expanded", "false");
    fireEvent.click(trigger);
    const tip = await screen.findByRole("dialog", { name: "Was heißt DKIM?" });
    expect(tip).toHaveTextContent("Digitale Unterschrift");
    expect(tip.style.transformOrigin).toMatch(/px/); // aus dem Auslöser
    await act(async () => { await Promise.resolve(); });
    expect(tip).toHaveFocus();
    fireEvent.keyDown(tip, { key: "Escape" });
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();
    expect(trigger).toHaveFocus();
  });

  it("schrumpft ohne reduzierte Bewegung erst zum Auslöser zurück, dann ist es weg", async () => {
    vi.useFakeTimers();
    const original = window.matchMedia;
    window.matchMedia = ((q: string) => ({ ...original(q), matches: false })) as typeof window.matchMedia;
    try {
      render(<Popover label="Konto" trigger="Konto">{(close) => <button role="menuitem" onClick={close}>Abmelden</button>}</Popover>);
      fireEvent.click(screen.getByRole("button", { name: "Konto" }));
      const menu = screen.getByRole("menu");
      expect(menu).toHaveClass("in");
      fireEvent.click(screen.getByRole("menuitem"));
      expect(menu).toHaveClass("out");
      act(() => { vi.advanceTimersByTime(MENU_EXIT_MS); });
      expect(screen.queryByRole("menu")).not.toBeInTheDocument();
    } finally {
      window.matchMedia = original;
      vi.useRealTimers();
    }
  });
});
