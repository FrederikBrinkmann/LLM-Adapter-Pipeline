import { useEffect, useState } from "react";
import type { FormEvent } from "react";
import { api } from "../api";
import type { RecordItem, Status } from "../api";
import { DataView } from "./DataView";
import { STATUSES, STATUS_LABELS, collectionLabel, formatDate, recordTitle } from "../format";

interface Props {
  record: RecordItem;
  onUpdated: (record: RecordItem) => void;
  onClose: () => void;
}

export function RecordDetail({ record, onUpdated, onClose }: Props) {
  const [status, setStatus] = useState<Status>(record.status);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<"status" | "note" | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    setStatus(record.status);
  }, [record.status]);

  const save = async (kind: "status" | "note", body: { status?: Status; note?: string }) => {
    setBusy(kind);
    setError(null);
    try {
      const updated = await api.updateRecord(record.tenant, record.collection, record.id, body);
      onUpdated(updated);
      return true;
    } catch (err) {
      setError(err instanceof Error ? err.message : "Speichern fehlgeschlagen");
      return false;
    } finally {
      setBusy(null);
    }
  };

  const handleStatus = (value: Status) => {
    const previous = status;
    setStatus(value);
    void save("status", { status: value }).then((ok) => {
      if (!ok) setStatus(previous);
    });
  };

  const handleNote = async (event: FormEvent<HTMLFormElement>) => {
    event.preventDefault();
    const text = note.trim();
    if (text === "") return;
    if (await save("note", { note: text })) setNote("");
  };

  return (
    <aside className="card detail" aria-label="Datensatz-Details">
      <div className="detail-head">
        <div>
          <h2>{recordTitle(record)}</h2>
        </div>
        <button type="button" className="close" onClick={onClose}>
          Schließen
        </button>
      </div>

      <p className="meta">
        {collectionLabel(record.collection)} Nr. {record.id}, eingegangen {formatDate(record.created_at)}
      </p>

      <section className="detail-section">
        <h3>Daten</h3>
        <DataView value={record.data} />
      </section>

      <section className="detail-section">
        <h3>Bearbeitung</h3>
      <div className="field">
        <label htmlFor="status-select">Status</label>
        <select
          id="status-select"
          value={status}
          disabled={busy !== null}
          onChange={(event) => handleStatus(event.target.value as Status)}
        >
          {STATUSES.map((value) => (
            <option key={value} value={value}>
              {STATUS_LABELS[value]}
            </option>
          ))}
        </select>
      </div>

      <form className="field" onSubmit={handleNote}>
        <label htmlFor="note-text">Notiz</label>
        <textarea
          id="note-text"
          rows={3}
          value={note}
          placeholder="Was ist als Nächstes zu tun?"
          onChange={(event) => setNote(event.target.value)}
        />
        <button type="submit" className="primary" disabled={note.trim() === "" || busy !== null}>
          Notiz hinzufügen
        </button>
      </form>

      {error && <p className="error" role="alert">{error}</p>}

        {record.notes.length > 0 && (
          <ol className="notes" style={{ marginTop: 16 }}>
            {record.notes.map((entry, index) => (
              <li key={`${entry.at}-${index}`}>
                <p>{entry.text}</p>
                <time dateTime={entry.at}>{formatDate(entry.at)}</time>
              </li>
            ))}
          </ol>
        )}
      </section>

      <details className="raw">
        <summary>Rohdaten (JSON)</summary>
        <pre>{JSON.stringify(record, null, 2)}</pre>
      </details>
    </aside>
  );
}
