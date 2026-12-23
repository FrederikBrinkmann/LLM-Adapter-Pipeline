// Kleine, wiederverwendbare UI-Bausteine ohne externe Bibliothek.
import React, {
  Children, cloneElement, createContext, isValidElement, useCallback, useContext, useEffect, useId, useLayoutEffect, useRef, useState,
  type ReactElement, type ReactNode,
} from "react";
import {
  PRIORITY_LABEL, REASON_LABEL, STATUS_LABEL, formatPercent,
  type DeliveryStatus, type JobStatus, type Priority,
} from "../api";
import { MENU_EXIT_MS, SkeletonLines, dialogOrigin, prefersReducedMotion, useDelayedFlag, useDialogOrigin, type Box } from "./motion";

/** Lädt Daten beim ersten Rendern und bei geänderten deps; reload() lädt erneut. */
export function useLoad<T>(loader: () => Promise<T>, deps: unknown[] = []) {
  const [data, setData] = useState<T | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState(true);
  // eslint-disable-next-line react-hooks/exhaustive-deps
  const run = useCallback(loader, deps);
  const reload = useCallback(async () => {
    setLoading(true);
    try {
      setData(await run());
      setError(null);
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
    } finally {
      setLoading(false);
    }
  }, [run]);
  useEffect(() => { void reload(); }, [reload]);
  return { data, error, loading, reload, setData };
}

/**
 * Führt eine Aktion aus und merkt sich Fehler und Ladezustand. Zählt Läufe und Fehler, damit
 * AsyncButton erkennt, ob ein Klick etwas ausgelöst hat und ob es geklappt hat.
 */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  /** Der Fehler selbst (z. B. ApiError mit Code), für ausführlichere Erklärungen */
  const [failure, setFailure] = useState<unknown>(null);
  const counts = useRef({ runs: 0, failures: 0, error: null as string | null });
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    counts.current.runs += 1;
    setBusy(true);
    setError(null);
    setFailure(null);
    try {
      return await fn();
    } catch (e) {
      const text = e instanceof Error ? e.message : String(e);
      counts.current.failures += 1;
      counts.current.error = text;
      setError(text);
      setFailure(e);
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  const stats = useCallback(() => ({ ...counts.current }), []);
  return { busy, error, setError, failure, run, stats };
}

const APP_TITLE = "Inbound Lab";

/** Setzt den Titel des Browser-Tabs; Screenreader sagen ihn beim Seitenwechsel an. */
export function useDocumentTitle(title: string | undefined) {
  useEffect(() => {
    if (title) document.title = `${title} · ${APP_TITLE}`;
  }, [title]);
}

export function PageHead({ title, sub, crumb, children }: { title: ReactNode; sub?: ReactNode; crumb?: ReactNode; children?: ReactNode }) {
  useDocumentTitle(typeof title === "string" ? title : undefined);
  return (
    <div className="page-head">
      <div>
        {crumb && <div className="crumb">{crumb}</div>}
        <h1>{title}</h1>
        {sub && <p className="sub">{sub}</p>}
      </div>
      {children && <div className="row">{children}</div>}
    </div>
  );
}

export function Alert({ children, kind }: { children: ReactNode; kind?: "ok" | "info" | "warn" }) {
  if (!children) return null;
  // Fehler sofort ansagen, Hinweise höflich
  return <div className={`alert ${kind ?? ""}`} role={kind ? "status" : "alert"}>{children}</div>;
}

/**
 * Ohne label: Daten werden geladen. Nach kurzer Verzögerung erscheint ein Platzhalter in der Form
 * des Inhalts (skeleton, sonst Zeilen), der Bereich ist aria-busy. Mit label: ein laufender
 * Vorgang („Wird ausgewertet …“) mit Spinner.
 */
export function Loading({ label, lines = 3, skeleton, what = "Inhalt" }: { label?: string; lines?: number; skeleton?: ReactNode; what?: string }) {
  const show = useDelayedFlag(!label);
  if (label) return <div className="row muted" role="status"><span className="spinner" aria-hidden="true" /> {label}</div>;
  return (
    <div className="load-region" aria-busy="true">
      <span className="sr-only" role="status">{what} wird geladen</span>
      {show && <div className="load-skeleton" aria-hidden="true">{skeleton ?? <SkeletonLines lines={lines} />}</div>}
    </div>
  );
}

export function Empty({ children, title, action }: { children?: ReactNode; title?: ReactNode; action?: ReactNode }) {
  return <div className="empty">{title && <b>{title}</b>}{children && <span>{children}</span>}{action}</div>;
}

const STATUS_KIND: Record<string, string> = {
  queued: "", processing: "te", needs_review: "warn", ready: "te", delivering: "te",
  delivered: "ok", rejected: "", failed: "err", pending: "", spam: "err",
};
export function StatusBadge({ status }: { status: JobStatus | DeliveryStatus | string }) {
  return <span className={`badge ${STATUS_KIND[status] ?? ""}`}><span className="dot" />{STATUS_LABEL[status] ?? status}</span>;
}

const PRIORITY_KIND: Record<string, string> = { low: "", medium: "te", high: "co", urgent: "err" };
export function PriorityBadge({ priority }: { priority: Priority | string | null }) {
  if (!priority) return <span className="faint">–</span>;
  return <span className={`badge ${PRIORITY_KIND[priority] ?? ""}`}>{PRIORITY_LABEL[priority] ?? priority}</span>;
}

export function ReasonBadges({ reasons }: { reasons: string[] }) {
  if (!reasons?.length) return null;
  return <span className="row" style={{ gap: 4 }}>{reasons.map((r) => <span key={r} className="badge warn">{REASON_LABEL[r] ?? r}</span>)}</span>;
}

export function confidenceColor(value: number | null | undefined): string {
  if (value === null || value === undefined) return "var(--line)";
  if (value >= 0.85) return "var(--te)";
  if (value >= 0.65) return "#e0b100";
  return "var(--co)";
}

export function ConfidenceBar({ value }: { value: number | null | undefined }) {
  return (
    <span className="conf" title="Sicherheit">
      <span>{formatPercent(value)}</span>
      <span className="bar"><i style={{ width: `${Math.round((value ?? 0) * 100)}%`, background: confidenceColor(value) }} /></span>
    </span>
  );
}

export function Json({ value }: { value: unknown }) {
  return <pre className="json">{JSON.stringify(value, null, 2)}</pre>;
}

const openModals: object[] = [];
const FOCUSABLE = 'a[href], button:not([disabled]), input:not([disabled]), select:not([disabled]), textarea:not([disabled]), [tabindex]:not([tabindex="-1"])';

/**
 * Dialog mit Fokusführung: Fokus geht beim Öffnen hinein, bleibt beim Tabben im Dialog und kehrt
 * beim Schließen zum auslösenden Element zurück. Escape und Klick auf den Hintergrund schließen.
 */
export function Modal({ title, onClose, children, wide, closeLabel = "Schließen", hideClose, closing }: { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean; closeLabel?: string; hideClose?: boolean; closing?: boolean }) {
  const titleId = useId();
  const ref = useRef<HTMLDivElement>(null);
  const close = useRef(onClose);
  close.current = onClose;
  // Vor dem ersten Rendern merken (autoFocus verschiebt den Fokus schon beim Einhängen)
  const previous = useRef(document.activeElement as HTMLElement | null);
  // Wächst aus dem Auslöser heraus und schrumpft beim Schließen dorthin zurück
  useDialogOrigin(ref, previous.current);

  useEffect(() => {
    const token = {};
    openModals.push(token);
    const dialog = ref.current;
    if (dialog && !dialog.contains(document.activeElement)) {
      const first = dialog.querySelector<HTMLElement>("[autofocus], [data-autofocus]") ?? dialog.querySelector<HTMLElement>(".dialog-body " + FOCUSABLE.split(", ").join(", .dialog-body "));
      (first ?? dialog).focus();
    }
    const onKey = (e: KeyboardEvent) => {
      if (openModals[openModals.length - 1] !== token) return; // nur der oberste Dialog reagiert
      if (e.key === "Escape") { close.current(); return; }
      if (e.key !== "Tab" || !dialog) return;
      const items = Array.from(dialog.querySelectorAll<HTMLElement>(FOCUSABLE));
      if (!items.length) return;
      const first = items[0], last = items[items.length - 1];
      if (e.shiftKey && document.activeElement === first) { e.preventDefault(); last.focus(); }
      else if (!e.shiftKey && document.activeElement === last) { e.preventDefault(); first.focus(); }
    };
    window.addEventListener("keydown", onKey);
    return () => {
      window.removeEventListener("keydown", onKey);
      openModals.splice(openModals.indexOf(token), 1);
      const before = previous.current;
      if (before && document.contains(before)) before.focus();
    };
  }, []);

  return (
    <div className={`overlay ${closing ? "out" : ""}`} onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div ref={ref} className={`dialog ${wide ? "wide" : ""} ${closing ? "out" : ""}`} role="dialog" aria-modal="true" aria-labelledby={titleId} tabIndex={-1}>
        <div className="row between"><h2 id={titleId}>{title}</h2>{!hideClose && <button type="button" className="btn ghost small" onClick={onClose}>{closeLabel}</button>}</div>
        <div className="dialog-body stack">{children}</div>
      </div>
    </div>
  );
}

// ---------- Bestätigen statt window.confirm ----------
export interface ConfirmOptions {
  title: string;
  message?: ReactNode;
  confirmLabel?: string;
  cancelLabel?: string;
  /** Rote Schaltfläche für Löschen, Widerrufen, Entfernen */
  danger?: boolean;
  /** Bei Unumkehrbarem: dieses Wort muss eingetippt werden */
  requireText?: string;
}
type ConfirmFn = (options: ConfirmOptions) => Promise<boolean>;
const ConfirmContext = createContext<ConfirmFn | null>(null);

export function ConfirmProvider({ children }: { children: ReactNode }) {
  const [state, setState] = useState<(ConfirmOptions & { resolve: (ok: boolean) => void; closing?: boolean }) | null>(null);
  const confirm = useCallback<ConfirmFn>((options) => new Promise((resolve) => setState({ ...options, resolve })), []);
  const finish = (ok: boolean) => {
    if (!state || state.closing) return;
    // Antwort sofort, der Dialog schrumpft danach kurz zum Auslöser zurück
    state.resolve(ok);
    if (prefersReducedMotion()) { setState(null); return; }
    const current = state;
    setState({ ...current, closing: true });
    window.setTimeout(() => setState((s) => (s === current || s?.resolve === current.resolve ? null : s)), MENU_EXIT_MS);
  };
  return (
    <ConfirmContext.Provider value={confirm}>
      {children}
      {state && <ConfirmDialog options={state} onDone={finish} closing={state.closing} />}
    </ConfirmContext.Provider>
  );
}

function ConfirmDialog({ options, onDone, closing }: { options: ConfirmOptions; onDone: (ok: boolean) => void; closing?: boolean }) {
  const [typed, setTyped] = useState("");
  const [error, setError] = useState<string | null>(null);
  const inputId = useId();
  const submit = () => {
    if (options.requireText && typed.trim() !== options.requireText) {
      setError(`Bitte „${options.requireText}“ genau so eingeben.`);
      return;
    }
    onDone(true);
  };
  return (
    <Modal title={options.title} onClose={() => onDone(false)} hideClose closing={closing}>
      <form className="stack" noValidate onSubmit={(e) => { e.preventDefault(); submit(); }}>
        {options.message && <div className="muted">{options.message}</div>}
        {options.requireText && (
          <Field label={<>Zum Bestätigen <b className="mono">{options.requireText}</b> eingeben</>} error={error} id={inputId}>
            <input value={typed} onChange={(e) => { setTyped(e.target.value); setError(null); }} autoComplete="off" spellCheck={false} data-autofocus />
          </Field>
        )}
        <div className="row end">
          <button type="button" className="btn ghost" onClick={() => onDone(false)} data-autofocus={options.requireText ? undefined : true}>{options.cancelLabel ?? "Abbrechen"}</button>
          <button type="submit" className={`btn ${options.danger ? "danger strong" : ""}`}>{options.confirmLabel ?? "Bestätigen"}</button>
        </div>
      </form>
    </Modal>
  );
}

/** Liefert confirm(options) → Promise<boolean>; außerhalb des Providers wie window.confirm. */
export function useConfirm(): ConfirmFn {
  const ctx = useContext(ConfirmContext);
  return ctx ?? (async (o) => window.confirm(o.title));
}

// ---------- Kurze Rückmeldungen ----------
type ToastKind = "ok" | "info" | "err";
interface ToastItem { id: number; text: string; kind: ToastKind; from: Box | null; leaving?: boolean }
type ToastFn = (text: string, kind?: ToastKind) => void;
const ToastContext = createContext<ToastFn>(() => undefined);
const TOAST_MS = 5000;

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<ToastItem[]>([]);
  const next = useRef(0);
  const remove = useCallback((id: number) => setItems((all) => all.filter((t) => t.id !== id)), []);
  const dismiss = useCallback((id: number) => {
    if (prefersReducedMotion()) { remove(id); return; }
    setItems((all) => all.map((t) => (t.id === id ? { ...t, leaving: true } : t)));
    window.setTimeout(() => remove(id), MENU_EXIT_MS);
  }, [remove]);
  const toast = useCallback<ToastFn>((text, kind = "ok") => {
    const id = ++next.current;
    // Auslöser merken: die Meldung kommt aus seiner Richtung
    const active = document.activeElement;
    const r = active && active !== document.body ? active.getBoundingClientRect() : null;
    const from = r ? { top: r.top, left: r.left, width: r.width, height: r.height } : null;
    setItems((all) => [...all.slice(-2), { id, text, kind, from }]);
    window.setTimeout(() => dismiss(id), TOAST_MS);
  }, [dismiss]);
  return (
    <ToastContext.Provider value={toast}>
      {children}
      <div className="toasts" role="status" aria-live="polite">
        {items.map((t) => <Toast key={t.id} item={t} onDismiss={() => dismiss(t.id)} />)}
      </div>
    </ToastContext.Provider>
  );
}

function Toast({ item, onDismiss }: { item: ToastItem; onDismiss: () => void }) {
  const ref = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    const r = el.getBoundingClientRect();
    el.style.transformOrigin = dialogOrigin(item.from, { top: r.top, left: r.left, width: r.width, height: r.height });
  }, [item.from]);
  return (
    <div ref={ref} className={`toast ${item.kind} ${item.leaving ? "out" : ""}`}>
      <span>{item.text}</span>
      <button type="button" className="linkbtn" onClick={onDismiss} aria-label="Meldung schließen">×</button>
    </div>
  );
}

export function useToast(): ToastFn {
  return useContext(ToastContext);
}

// ---------- Formulare ----------
/**
 * Beschriftetes Eingabefeld mit Hinweis und Fehlermeldung. Verknüpft Feld, Hinweis und Fehler
 * für Screenreader (aria-describedby, aria-invalid).
 */
export function Field({ label, hint, error, children, id }: { label: ReactNode; hint?: ReactNode; error?: string | null; children: ReactElement; id?: string }) {
  const auto = useId();
  const fieldId = id ?? auto;
  const hintId = `${fieldId}-hint`, errorId = `${fieldId}-error`;
  const describedBy = [hint ? hintId : null, error ? errorId : null].filter(Boolean).join(" ") || undefined;
  const child = Children.only(children);
  const control = isValidElement(child)
    ? cloneElement(child as ReactElement<Record<string, unknown>>, { id: fieldId, "aria-invalid": error ? true : undefined, "aria-describedby": describedBy })
    : child;
  return (
    <div className="field">
      <label htmlFor={fieldId}>{label}</label>
      {control}
      {hint && <span className="hint" id={hintId}>{hint}</span>}
      {error && <span className="field-error" id={errorId}>{error}</span>}
    </div>
  );
}

/** Kopiert einen Wert in die Zwischenablage und sagt das Ergebnis an. */
export function CopyButton({ value, label = "Kopieren", className = "btn ghost small" }: { value: string; label?: string; className?: string }) {
  const [state, setState] = useState<"idle" | "ok" | "err">("idle");
  const copy = async () => {
    try {
      await navigator.clipboard.writeText(value);
      setState("ok");
    } catch {
      setState("err");
    }
  };
  return (
    <>
      <button type="button" className={className} onClick={() => void copy()}>{state === "ok" ? "Kopiert" : label}</button>
      <span className="sr-only" role="status">{state === "ok" ? "In die Zwischenablage kopiert" : state === "err" ? "Kopieren nicht möglich, bitte von Hand markieren" : ""}</span>
    </>
  );
}

/** „Weitere laden“ unter Tabellen, mit Anzahl der angezeigten Einträge. */
export function LoadMore({ shown, hasMore, busy, onMore }: { shown: number; hasMore: boolean; busy?: boolean; onMore: () => void }) {
  if (!shown) return null;
  return (
    <div className="row between load-more">
      <span className="small muted">{shown === 1 ? "1 Eintrag" : `${shown} Einträge`} angezeigt</span>
      {hasMore && (
        <button type="button" className={`btn ghost small ${busy ? "is-pending" : ""}`} aria-busy={busy || undefined} aria-disabled={busy || undefined}
                onClick={() => !busy && onMore()}>
          {busy && <span className="spinner small" aria-hidden="true" />}Weitere laden
        </button>
      )}
    </div>
  );
}

export function Tabs<T extends string>({ value, onChange, items, className, label }: { value: T; onChange: (v: T) => void; items: { key: T; label: ReactNode }[]; className?: string; label?: string }) {
  // Pfeiltasten wechseln zwischen den Reitern (WAI-ARIA Tabs)
  const onKey = (e: React.KeyboardEvent<HTMLDivElement>) => {
    if (e.key !== "ArrowRight" && e.key !== "ArrowLeft") return;
    const index = items.findIndex((i) => i.key === value);
    const nextIndex = (index + (e.key === "ArrowRight" ? 1 : -1) + items.length) % items.length;
    onChange(items[nextIndex].key);
    const buttons = e.currentTarget.querySelectorAll<HTMLButtonElement>("[role=tab]");
    buttons[nextIndex]?.focus();
  };
  return (
    <div className={`tabs ${className ?? ""}`} role="tablist" aria-label={label} onKeyDown={onKey}>
      {items.map((item) => (
        <button key={item.key} type="button" role="tab" aria-selected={value === item.key} tabIndex={value === item.key ? 0 : -1} className={value === item.key ? "active" : ""} onClick={() => onChange(item.key)}>
          {item.label}
        </button>
      ))}
    </div>
  );
}
