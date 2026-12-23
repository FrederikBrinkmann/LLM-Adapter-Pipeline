// Bewegung und Rückmeldung: Ladeplatzhalter, Schaltflächen mit Fortschritt, Menüs aus ihrem Auslöser.
// Nur CSS und kleine Hooks; bei "Bewegung reduzieren" entfallen Übergänge, die Abläufe bleiben gleich.
import {
  useCallback, useEffect, useId, useLayoutEffect, useRef, useState,
  type ButtonHTMLAttributes, type CSSProperties, type FormEvent, type KeyboardEvent as ReactKeyboardEvent, type ReactNode, type RefObject,
} from "react";

export function prefersReducedMotion(): boolean {
  return typeof window !== "undefined" && !!window.matchMedia?.("(prefers-reduced-motion: reduce)").matches;
}

// ---------- Laden ohne Flackern ----------
export const SKELETON_DELAY_MS = 150;
export const SKELETON_MIN_MS = 300;
export const CROSSFADE_MS = 180;

/**
 * Zeigt einen Ladezustand erst nach `delay` (schnelle Antworten blitzen nicht auf) und dann
 * mindestens `minDuration` lang (kein kurzes Aufflackern). Liefert, ob der Platzhalter sichtbar ist.
 */
export function useDelayedFlag(active: boolean, { delay = SKELETON_DELAY_MS, minDuration = SKELETON_MIN_MS } = {}): boolean {
  const [shown, setShown] = useState(false);
  const shownAt = useRef(0);
  useEffect(() => {
    if (active) {
      if (shown) return;
      const timer = window.setTimeout(() => { shownAt.current = Date.now(); setShown(true); }, delay);
      return () => window.clearTimeout(timer);
    }
    if (!shown) return;
    const rest = minDuration - (Date.now() - shownAt.current);
    if (rest <= 0) { setShown(false); return; }
    const timer = window.setTimeout(() => setShown(false), rest);
    return () => window.clearTimeout(timer);
  }, [active, shown, delay, minDuration]);
  return shown;
}

type Phase = "wait" | "skeleton" | "handoff" | "content";

/**
 * Bereich, der lädt: aria-busy, nach kurzer Verzögerung ein Platzhalter in der Form des Inhalts,
 * dann ein kurzes Überblenden zum Inhalt. Der Inhalt kommt als Funktion der geladenen Daten.
 */
export function LoadRegion<T>({ data, error, skeleton, children, label = "Inhalt", className }: {
  data: T | null | undefined;
  error?: string | null;
  skeleton: ReactNode;
  children: (data: T) => ReactNode;
  label?: string;
  className?: string;
}) {
  const loading = (data === null || data === undefined) && !error;
  const showSkeleton = useDelayedFlag(loading);
  const [phase, setPhase] = useState<Phase>(loading ? "wait" : "content");
  useEffect(() => {
    if (loading || showSkeleton) { setPhase(showSkeleton ? "skeleton" : "wait"); return; }
    if (phase === "skeleton" && !prefersReducedMotion()) {
      setPhase("handoff");
      const timer = window.setTimeout(() => setPhase("content"), CROSSFADE_MS);
      return () => window.clearTimeout(timer);
    }
    if (phase !== "handoff") setPhase("content");
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [loading, showSkeleton]);
  const ready = !loading && !showSkeleton && data !== null && data !== undefined;
  return (
    <div className={`load-region ${phase === "handoff" ? "handoff" : ""} ${className ?? ""}`} aria-busy={!ready}>
      {!ready && <span className="sr-only" role="status">{label} wird geladen</span>}
      {(phase === "skeleton" || phase === "handoff") && <div className="load-skeleton" aria-hidden="true">{skeleton}</div>}
      {ready && <div className={phase === "handoff" ? "load-content entering" : "load-content"}>{children(data as T)}</div>}
    </div>
  );
}

/** Grauer Block mit sanftem Schimmer; Breite und Höhe wie das, was später dort steht. */
export function Bone({ w = "100%", h = 12, r, style }: { w?: number | string; h?: number | string; r?: number; style?: CSSProperties }) {
  return <span className="bone" style={{ width: w, height: h, borderRadius: r, ...style }} />;
}

const WIDTHS = ["72%", "54%", "88%", "63%", "47%", "80%", "58%"];

export function SkeletonLines({ lines = 3 }: { lines?: number }) {
  return <div className="sk-lines">{Array.from({ length: lines }, (_, i) => <Bone key={i} w={WIDTHS[i % WIDTHS.length]} />)}</div>;
}

/** Tabelle wie in Listen (Posteingang, Anwendungsfälle, Mitglieder, Protokoll). */
export function SkeletonTable({ rows = 6, cols = 5, head = true }: { rows?: number; cols?: number; head?: boolean }) {
  return (
    <div className="sk-table" style={{ gridTemplateColumns: `repeat(${cols}, minmax(0, 1fr))` }}>
      {head && Array.from({ length: cols }, (_, c) => <Bone key={`h${c}`} h={10} w={c === 0 ? "60%" : "40%"} />)}
      {Array.from({ length: rows * cols }, (_, i) => <Bone key={i} w={WIDTHS[(i * 3) % WIDTHS.length]} />)}
    </div>
  );
}

/** Kacheln wie auf der Übersicht. */
export function SkeletonCards({ count = 4 }: { count?: number }) {
  return (
    <div className="sk-cards">
      {Array.from({ length: count }, (_, i) => (
        <div key={i} className="card sk-card"><Bone w="45%" h={10} /><Bone w="30%" h={26} /><Bone w="70%" h={10} /></div>
      ))}
    </div>
  );
}

/** Karten mit Kopfzeile und Angaben, wie die Postfächer. */
export function SkeletonList({ items = 2 }: { items?: number }) {
  return (
    <div className="stack">
      {Array.from({ length: items }, (_, i) => (
        <div key={i} className="card stack tight">
          <div className="row between"><Bone w="35%" h={16} /><Bone w={110} h={28} r={8} /></div>
          <Bone w="60%" /><Bone w="45%" />
        </div>
      ))}
    </div>
  );
}

/** Vorgang: Mail links, Felder in der Mitte, Ziel rechts. */
export function SkeletonDetail() {
  return (
    <div className="sk-detail">
      <div className="card stack tight"><Bone w="50%" h={14} /><SkeletonLines lines={7} /></div>
      <div className="card stack tight"><Bone w="40%" h={14} />{[0, 1, 2, 3, 4].map((i) => <div key={i} className="stack tight"><Bone w="30%" h={9} /><Bone h={30} r={8} /></div>)}</div>
      <div className="card stack tight"><Bone w="45%" h={14} /><SkeletonLines lines={4} /><Bone w={140} h={34} r={8} /></div>
    </div>
  );
}

// ---------- Schaltflächen mit Fortschritt ----------
export type AsyncState = "idle" | "pending" | "success" | "error";

/** Was AsyncButton von useAction braucht: ob gerade etwas läuft und Zähler für Läufe und Fehler. */
export interface ActionTracker {
  busy: boolean;
  stats: () => { runs: number; failures: number; error: string | null };
}

export const SUCCESS_MS = 1600;
export const ERROR_MS = 2400;

/**
 * Hält den Zustand einer asynchronen Aktion: wartend, erfolgreich, fehlgeschlagen, danach zurück
 * auf normal. Ein zweiter Klick während der Arbeit wird ignoriert.
 *
 * Mit `tracker` (aus useAction) entscheidet, was dort passiert ist: kein Lauf = abgebrochen (z. B.
 * Bestätigung verneint), ein Fehler = fehlgeschlagen. Ohne tracker zählt, ob das Promise erfüllt wird;
 * `false` als Ergebnis heißt abgebrochen.
 */
export function useAsyncAction(tracker?: ActionTracker) {
  const [state, setState] = useState<AsyncState>("idle");
  const [message, setMessage] = useState<string | null>(null);
  const inFlight = useRef(false);
  const mounted = useRef(true);
  const timer = useRef<number>();
  useEffect(() => () => { mounted.current = false; window.clearTimeout(timer.current); }, []);

  const settle = useCallback((next: AsyncState, text: string | null = null) => {
    if (!mounted.current) return;
    window.clearTimeout(timer.current);
    setState(next);
    setMessage(text);
    if (next === "success" || next === "error") {
      timer.current = window.setTimeout(() => mounted.current && setState("idle"), next === "success" ? SUCCESS_MS : ERROR_MS);
    }
  }, []);

  const trigger = useCallback(async (fn: () => Promise<unknown> | unknown) => {
    if (inFlight.current || tracker?.busy) return;
    inFlight.current = true;
    const before = tracker?.stats();
    settle("pending");
    try {
      const result = await fn();
      if (tracker && before) {
        const after = tracker.stats();
        if (after.failures > before.failures) settle("error", after.error);
        else if (after.runs > before.runs) settle("success");
        else settle("idle");
      } else settle(result === false ? "idle" : "success");
    } catch (e) {
      settle("error", e instanceof Error ? e.message : String(e));
    } finally {
      inFlight.current = false;
    }
  }, [tracker, settle]);
  return { state, message, trigger, pending: state === "pending" };
}
export type AsyncControl = ReturnType<typeof useAsyncAction>;

/**
 * Für Formulare: onSubmit löst die Aktion aus (Enter und Klick gleich), die Schaltfläche
 * <AsyncButton type="submit" control={control}> zeigt den Zustand.
 */
export function useAsyncSubmit(handler: (e: FormEvent) => Promise<unknown> | unknown, tracker?: ActionTracker) {
  const control = useAsyncAction(tracker);
  const onSubmit = (e: FormEvent) => { e.preventDefault(); void control.trigger(() => handler(e)); };
  return { control, onSubmit };
}

const Check = () => (
  <svg className="ab-icon" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M3 8.5l3.2 3L13 4.5" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" strokeLinejoin="round" /></svg>
);
const Cross = () => (
  <svg className="ab-icon" viewBox="0 0 16 16" width="14" height="14" aria-hidden="true"><path d="M4.5 4.5l7 7m0-7l-7 7" fill="none" stroke="currentColor" strokeWidth="2" strokeLinecap="round" /></svg>
);

type ButtonProps = Omit<ButtonHTMLAttributes<HTMLButtonElement>, "onClick" | "children">;

/**
 * Schaltfläche für Aktionen mit Wartezeit. Behält ihre Breite (alle Beschriftungen liegen
 * übereinander), zeigt Spinner und Fortschrittsbalken, danach kurz Erfolg oder Fehler und sagt
 * jeden Wechsel für Screenreader an. Bleibt fokussierbar, ignoriert aber weitere Klicks.
 */
export function AsyncButton({
  onClick, control, children, pendingLabel = "Einen Moment …", successLabel = "Erledigt", errorLabel = "Fehlgeschlagen",
  action, className = "btn", disabled, type = "button", ...rest
}: ButtonProps & {
  /** Aktion beim Klick; bei Formularen stattdessen `control` und type="submit" */
  onClick?: () => Promise<unknown> | unknown;
  /** Zustand von außen (useAsyncAction), z. B. wenn das Formular beim Absenden auslöst */
  control?: AsyncControl;
  children: ReactNode;
  pendingLabel?: ReactNode;
  successLabel?: ReactNode;
  errorLabel?: ReactNode;
  /** useAction() der Seite: andere Aktionen sperren diese Schaltfläche, Fehler kommen von dort */
  action?: ActionTracker;
}) {
  const own = useAsyncAction(action);
  const { state, trigger } = control ?? own;
  const blocked = state === "pending" || !!action?.busy;
  const labels: [AsyncState, ReactNode][] = [["idle", children], ["pending", pendingLabel], ["success", successLabel], ["error", errorLabel]];
  const announce = state === "pending" ? pendingLabel : state === "success" ? successLabel : state === "error" ? errorLabel : "";
  return (
    <>
      <button
        {...rest}
        type={type}
        className={`${className} async-btn is-${state}`}
        disabled={disabled}
        aria-disabled={blocked || undefined}
        aria-busy={state === "pending" || undefined}
        data-state={state}
        onClick={(e) => {
          if (blocked) { e.preventDefault(); return; }
          if (!onClick) return; // Formular: das Absenden löst control.trigger aus
          if (type === "submit") e.preventDefault();
          void trigger(onClick);
        }}
      >
        <span className="ab-labels">
          {labels.map(([key, label]) => (
            <span key={key} className={`ab-label ${key === state ? "on" : ""}`} aria-hidden={key === state ? undefined : true}>
              {key === "pending" && <span className="spinner small" aria-hidden="true" />}
              {key === "success" && <Check />}
              {key === "error" && <Cross />}
              {label}
            </span>
          ))}
        </span>
        {state === "pending" && <span className="ab-progress" aria-hidden="true" />}
      </button>
      <span className="sr-only" role="status" aria-live="polite">{typeof announce === "string" ? announce : ""}</span>
    </>
  );
}

// ---------- Menüs und Dialoge aus ihrem Auslöser ----------
export type Placement = "bottom-start" | "bottom-end" | "top-start" | "top-end";
export interface Box { top: number; left: number; width: number; height: number }

/**
 * Lage eines Menüs am Auslöser. Passt es unten (oben) nicht hin, klappt es auf die andere Seite,
 * ragt es seitlich hinaus, richtet es sich an der anderen Kante aus. transform-origin zeigt immer
 * auf die Mitte der Kante des Auslösers, damit das Menü aus ihm heraus wächst.
 */
export function computeOrigin(trigger: Box, size: { width: number; height: number }, viewport: { width: number; height: number },
  placement: Placement = "bottom-start", gap = 6, margin = 8) {
  let [vertical, horizontal] = placement.split("-") as ["top" | "bottom", "start" | "end"];
  const below = viewport.height - (trigger.top + trigger.height) - gap - margin;
  const above = trigger.top - gap - margin;
  if (vertical === "bottom" && size.height > below && above > below) vertical = "top";
  else if (vertical === "top" && size.height > above && below > above) vertical = "bottom";
  const startLeft = trigger.left;
  const endLeft = trigger.left + trigger.width - size.width;
  if (horizontal === "start" && startLeft + size.width > viewport.width - margin && endLeft >= margin) horizontal = "end";
  else if (horizontal === "end" && endLeft < margin && startLeft + size.width <= viewport.width - margin) horizontal = "start";
  const rawLeft = horizontal === "start" ? startLeft : endLeft;
  const left = Math.max(margin, Math.min(rawLeft, viewport.width - margin - size.width));
  const top = vertical === "bottom" ? trigger.top + trigger.height + gap : trigger.top - gap - size.height;
  const originX = Math.max(0, Math.min(size.width, trigger.left + trigger.width / 2 - left));
  const originY = vertical === "bottom" ? 0 : size.height;
  return {
    placement: `${vertical}-${horizontal}` as Placement,
    top: Math.round(top), left: Math.round(left),
    originX: Math.round(originX), originY: Math.round(originY),
    transformOrigin: `${Math.round(originX)}px ${Math.round(originY)}px`,
  };
}

/** transform-origin eines zentrierten Dialogs, damit er aus dem Auslöser wächst (darf außerhalb liegen). */
export function dialogOrigin(trigger: Box | null, dialog: Box): string {
  if (!trigger) return "50% 50%";
  const x = trigger.left + trigger.width / 2 - dialog.left;
  const y = trigger.top + trigger.height / 2 - dialog.top;
  return `${Math.round(x)}px ${Math.round(y)}px`;
}

function boxOf(el: Element): Box {
  const r = el.getBoundingClientRect();
  return { top: r.top, left: r.left, width: r.width, height: r.height };
}

/** Dialog wächst aus dem Element, das ihn geöffnet hat (beim Öffnen fokussiert). */
export function useDialogOrigin(ref: RefObject<HTMLElement>, trigger: HTMLElement | null) {
  useLayoutEffect(() => {
    const dialog = ref.current;
    if (!dialog) return;
    const usable = trigger && trigger !== document.body && document.contains(trigger) ? boxOf(trigger) : null;
    dialog.style.transformOrigin = dialogOrigin(usable, boxOf(dialog));
  }, [ref, trigger]);
}

export const MENU_EXIT_MS = 120;

/**
 * Aufklappmenü am Auslöser: wächst aus ihm heraus, klappt am Rand um, nimmt den Fokus auf und gibt
 * ihn beim Schließen (Escape, Klick daneben, Auswahl) an den Auslöser zurück. Pfeiltasten wandern
 * durch die Einträge.
 */
export function Popover({ label, trigger, children, placement = "bottom-start", className = "", role = "menu", triggerClassName, triggerLabel }: {
  label: string;
  /** Name des Auslösers für Screenreader, wenn sein Inhalt nicht reicht */
  triggerLabel?: string;
  trigger: ReactNode;
  children: (close: () => void) => ReactNode;
  placement?: Placement;
  className?: string;
  role?: "menu" | "dialog";
  triggerClassName?: string;
}) {
  const [open, setOpen] = useState(false);
  const [closing, setClosing] = useState(false);
  const [pos, setPos] = useState<ReturnType<typeof computeOrigin> | null>(null);
  const button = useRef<HTMLButtonElement>(null);
  const panel = useRef<HTMLDivElement>(null);
  const id = useId();

  const close = useCallback((focusTrigger = true) => {
    if (!open || closing) return;
    const done = () => { setOpen(false); setClosing(false); setPos(null); if (focusTrigger) button.current?.focus(); };
    if (prefersReducedMotion()) { done(); return; }
    setClosing(true);
    window.setTimeout(done, MENU_EXIT_MS);
  }, [open, closing]);

  useLayoutEffect(() => {
    if (!open || !panel.current || !button.current) return;
    const measure = () => {
      if (!panel.current || !button.current) return;
      const p = panel.current.getBoundingClientRect();
      setPos(computeOrigin(boxOf(button.current), { width: p.width, height: p.height },
        { width: window.innerWidth, height: window.innerHeight }, placement));
    };
    measure();
    // Beim Scrollen und bei neuer Fenstergröße am Auslöser bleiben
    window.addEventListener("resize", measure);
    window.addEventListener("scroll", measure, true);
    return () => { window.removeEventListener("resize", measure); window.removeEventListener("scroll", measure, true); };
  }, [open, placement]);

  useEffect(() => {
    if (!open || !pos) return;
    const first = panel.current?.querySelector<HTMLElement>('[role="menuitem"], a, button, [tabindex="-1"]');
    (first ?? panel.current)?.focus();
  }, [open, pos]);

  useEffect(() => {
    if (!open) return;
    const onDown = (e: MouseEvent) => {
      const target = e.target as Node;
      if (!panel.current?.contains(target) && !button.current?.contains(target)) close(false);
    };
    document.addEventListener("mousedown", onDown);
    return () => document.removeEventListener("mousedown", onDown);
  }, [open, close]);

  const onKey = (e: ReactKeyboardEvent) => {
    if (e.key === "Escape") { e.stopPropagation(); close(); return; }
    if (e.key === "Tab") { close(false); return; }
    if (role !== "menu" || !["ArrowDown", "ArrowUp", "Home", "End"].includes(e.key)) return;
    e.preventDefault();
    const items = Array.from(panel.current?.querySelectorAll<HTMLElement>('[role="menuitem"]') ?? []);
    const index = items.indexOf(document.activeElement as HTMLElement);
    const next = e.key === "Home" ? 0 : e.key === "End" ? items.length - 1
      : (index + (e.key === "ArrowDown" ? 1 : -1) + items.length) % items.length;
    items[next]?.focus();
  };

  return (
    <>
      <button ref={button} type="button" className={triggerClassName} aria-label={triggerLabel} aria-haspopup={role} aria-expanded={open} aria-controls={open ? id : undefined}
              onClick={() => (open ? close() : setOpen(true))}>
        {trigger}
      </button>
      {open && (
        <div
          ref={panel} id={id} role={role} aria-label={label} tabIndex={-1} onKeyDown={onKey}
          className={`popover ${pos ? "in" : ""} ${closing ? "out" : ""} place-${pos?.placement ?? placement} ${className}`}
          style={pos ? { top: pos.top, left: pos.left, transformOrigin: pos.transformOrigin } : { top: 0, left: 0, visibility: "hidden" }}
        >
          {children(() => close())}
        </div>
      )}
    </>
  );
}

/** Kleines „?“ neben einem Fachbegriff; öffnet eine kurze Erklärung am Auslöser. */
export function InfoTip({ term, children }: { term: string; children: ReactNode }) {
  return (
    <Popover
      label={`Was heißt ${term}?`} role="dialog" className="note" triggerClassName="info-tip"
      trigger={<><span aria-hidden="true">?</span><span className="sr-only">Was heißt {term}?</span></>}
    >
      {() => <p style={{ margin: 0 }}><b>{term}:</b> {children}</p>}
    </Popover>
  );
}
