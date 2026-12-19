// Zeigt den Mailtext und markiert die Belegstellen der ausgelesenen Felder.
import { Fragment, useEffect, useRef } from "react";
import type { FieldResult } from "../api";

interface Props {
  text: string;
  fields?: Record<string, FieldResult>;
  active?: string | null;
  onSelect?: (field: string) => void;
  subject?: string | null;
  sender?: string | null;
}

export function MailView({ text, fields = {}, active, onSelect, subject, sender }: Props) {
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
    ref.current.querySelector(`mark[data-field="${active}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
  }, [active]);

  return (
    <div>
      {(subject || sender) && (
        <dl className="mail-head">
          {sender && <><dt>Von</dt><dd>{sender}</dd></>}
          {subject && <><dt>Betreff</dt><dd><b>{subject}</b></dd></>}
        </dl>
      )}
      <div className="mail" ref={ref}>
        {parts.map((part, i) =>
          part.name ? (
            <mark key={i} data-field={part.name} title={part.name} className={active === part.name ? "active" : ""} onClick={() => onSelect?.(part.name!)}>
              {part.text}
            </mark>
          ) : (
            <Fragment key={i}>{part.text}</Fragment>
          ),
        )}
      </div>
    </div>
  );
}
