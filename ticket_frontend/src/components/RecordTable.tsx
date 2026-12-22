import type { KeyboardEvent } from "react";
import type { RecordItem } from "../api";
import { STATUS_LABELS, formatDate, priorityClass, priorityLabel, recordTitle } from "../format";
import { fieldLabel, fieldValue } from "../labels";

interface Props {
  items: RecordItem[];
  extraKeys: string[];
  freshIds: Set<number>;
  selectedId: number | null;
  onSelect: (id: number) => void;
}

/** Verschachtelte Angaben stehen nur im Datensatz */
function cellText(key: string, value: unknown): string {
  return typeof value === "object" ? "–" : fieldValue(key, value);
}

export function RecordTable({ items, extraKeys, freshIds, selectedId, onSelect }: Props) {
  const handleKey = (event: KeyboardEvent<HTMLTableRowElement>, id: number) => {
    if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      onSelect(id);
    }
  };

  return (
    <div className="table-scroll">
      <table className="records">
        <thead>
          <tr>
            <th>Nr.</th>
            <th>Vorgang</th>
            <th>Priorität</th>
            <th>Status</th>
            <th>Eingang</th>
            {extraKeys.map((key) => (
              <th key={key}>{fieldLabel(key)}</th>
            ))}
          </tr>
        </thead>
        <tbody>
          {items.map((record) => {
            const classes = [
              record.id === selectedId ? "selected" : "",
              freshIds.has(record.id) ? "fresh" : "",
            ]
              .filter(Boolean)
              .join(" ");
            return (
              <tr
                key={record.id}
                className={classes}
                tabIndex={0}
                aria-selected={record.id === selectedId}
                onClick={() => onSelect(record.id)}
                onKeyDown={(event) => handleKey(event, record.id)}
              >
                <td className="num">{record.id}</td>
                <td className="title-cell">{recordTitle(record)}</td>
                <td>
                  <span className={`pill ${priorityClass(record.data.priority)}`}>
                    {priorityLabel(record.data.priority)}
                  </span>
                </td>
                <td>
                  <span className={`pill status-${record.status}`}>
                    {STATUS_LABELS[record.status] ?? record.status}
                  </span>
                </td>
                <td className="nowrap num">{formatDate(record.created_at)}</td>
                {extraKeys.map((key) => (
                  <td key={key}>{cellText(key, record.data[key])}</td>
                ))}
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}
