import type { CollectionInfo } from "../api";
import { collectionLabel } from "../format";

interface Props {
  collections: CollectionInfo[];
  active: string | null;
  onSelect: (name: string) => void;
  onClear: () => void;
}

export function CollectionList({ collections, active, onSelect, onClear }: Props) {
  return (
    <aside aria-label="Sammlungen">
      {collections.length > 0 && (
        <ul className="collections">
          {collections.map((collection) => {
            const isActive = collection.name === active;
            return (
              <li key={collection.name}>
                <button
                  type="button"
                  className={`collection${isActive ? " active" : ""}`}
                  aria-pressed={isActive}
                  onClick={() => onSelect(collection.name)}
                >
                  <span>{collectionLabel(collection.name)}</span>
                  <span className="count">{collection.count}</span>
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {collections.length > 0 && (
        <button type="button" className="clear-button" onClick={onClear}>
          Alle Datensätze löschen
        </button>
      )}
    </aside>
  );
}
