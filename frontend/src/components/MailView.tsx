// Mailtext mit markierten Belegstellen der ausgelesenen Felder.
import { Fragment, useEffect, useRef } from "react";
import type { FieldResult } from "../api";

interface Props {
  text: string;
  fields?: Record<string, FieldResult>;
  active?: string | null;
  onSelect?: (field: string) => void;
  onHover?: (field: string | null) => void;
  subject?: string | null;
  sender?: string | null;
  /** Nur diese Felder markieren (Vorführmodus); undefined = alle */
  revealed?: string[];
  labels?: Record<string, string>;
  boxed?: boolean;
}

export function MailView({ text, fields = {}, active, onSelect, onHover, subject, sender, revealed, labels = {}, boxed }: Props) {
  const ref = useRef<HTMLDivElement>(null);
  // Nicht überlappende Spannen, sortiert; bei Überlappung gewinnt die frühere
  const spans = Object.entries(fields)
    .filter(([, f]) => f.span && f.evidence_found)
    .map(([name, f]) => ({ name, start: f.span![0], end: f.span![1] }))
    .sort((a, b) => a.start - b.start || b.end - a.end);
  const parts: { text: string; name?: string }[] = [];
  let pos = 0;
  for (const span of spans) {
    if (span.start < pos) continue;
    if (span.start > pos) parts.push({ text: text.slice(pos, span.start) });
    parts.push({ text: text.slice(span.start, span.end), name: span.name });
    pos = span.end;
  }
  if (pos < text.length) parts.push({ text: text.slice(pos) });

  useEffect(() => {
    if (!active || !ref.current) return;
    const mark = ref.current.querySelector(`mark[data-field="${CSS.escape(active)}"]`);
    mark?.scrollIntoView({ block: "nearest", behavior: "smooth" });
  }, [active]);

  return (
    <div>
      {(subject || sender) && (
        <dl className="mail-head">
          {sender && <><dt>Von</dt><dd>{sender}</dd></>}
          {subject && <><dt>Betreff</dt><dd><b>{subject}</b></dd></>}
        </dl>
      )}
      <div className={`mail ${boxed ? "boxed" : ""}`} ref={ref}>
        {parts.map((part, i) => {
          if (!part.name) return <Fragment key={i}>{part.text}</Fragment>;
          const shown = !revealed || revealed.includes(part.name);
          const isNew = revealed && revealed[revealed.length - 1] === part.name;
          return (
            <mark
              key={i}
              data-field={part.name}
              title={shown ? labels[part.name] ?? part.name : undefined}
              className={[!shown && "dim", active === part.name && "active", isNew && "pop"].filter(Boolean).join(" ")}
              onClick={() => shown && onSelect?.(part.name!)}
              onMouseEnter={() => shown && onHover?.(part.name!)}
              onMouseLeave={() => onHover?.(null)}
            >
              {part.text}
            </mark>
          );
        })}
      </div>
    </div>
  );
}
