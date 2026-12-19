// Kleine, wiederverwendbare UI-Bausteine ohne externe Bibliothek.
import { useCallback, useEffect, useState, type ReactNode } from "react";
import {
  PRIORITY_LABEL, REASON_LABEL, STATUS_LABEL, formatPercent,
  type DeliveryStatus, type JobStatus, type Priority,
} from "../api";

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

/** Führt eine Aktion aus und merkt sich Fehler und Ladezustand. */
export function useAction() {
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const run = useCallback(async <T,>(fn: () => Promise<T>): Promise<T | undefined> => {
    setBusy(true);
    setError(null);
    try {
      return await fn();
    } catch (e) {
      setError(e instanceof Error ? e.message : String(e));
      return undefined;
    } finally {
      setBusy(false);
    }
  }, []);
  return { busy, error, setError, run };
}

export function PageHead({ title, sub, crumb, children }: { title: ReactNode; sub?: ReactNode; crumb?: ReactNode; children?: ReactNode }) {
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
  return <div className={`alert ${kind ?? ""}`}>{children}</div>;
}

export function Loading({ label = "Lädt …" }: { label?: string }) {
  return <div className="row muted"><span className="spinner" /> {label}</div>;
}

export function Empty({ children, title, action }: { children?: ReactNode; title?: ReactNode; action?: ReactNode }) {
  return <div className="empty">{title && <b>{title}</b>}{children && <span>{children}</span>}{action}</div>;
}

const STATUS_KIND: Record<string, string> = {
  queued: "", processing: "te", needs_review: "warn", ready: "te", delivering: "te",
  delivered: "ok", rejected: "", failed: "err", pending: "",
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

export function Modal({ title, onClose, children, wide }: { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="overlay" onMouseDown={(e) => e.target === e.currentTarget && onClose()}>
      <div className={`dialog ${wide ? "wide" : ""}`} role="dialog" aria-modal="true">
        <div className="row between"><h2>{title}</h2><button className="btn ghost small" onClick={onClose}>Schließen</button></div>
        {children}
      </div>
    </div>
  );
}

export function Tabs<T extends string>({ value, onChange, items, className }: { value: T; onChange: (v: T) => void; items: { key: T; label: ReactNode }[]; className?: string }) {
  return (
    <div className={`tabs ${className ?? ""}`} role="tablist">
      {items.map((item) => (
        <button key={item.key} role="tab" aria-selected={value === item.key} className={value === item.key ? "active" : ""} onClick={() => onChange(item.key)}>
          {item.label}
        </button>
      ))}
    </div>
  );
}
