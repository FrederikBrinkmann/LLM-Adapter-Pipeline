export type Status = "neu" | "in_bearbeitung" | "wartet" | "erledigt";

export interface CollectionInfo {
  name: string;
  count: number;
}

export interface Note {
  text: string;
  at: string;
}

export interface RecordItem {
  id: number;
  tenant: string;
  collection: string;
  status: Status;
  idempotency_key: string | null;
  data: Record<string, unknown>;
  notes: Note[];
  created_at: string;
  updated_at: string;
}

export interface RecordPatch {
  status?: Status;
  note?: string;
}

const BASE = "/api";

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(`${BASE}${path}`, {
    ...init,
    headers: init?.body ? { "Content-Type": "application/json" } : undefined,
  });
  if (!res.ok) {
    throw new Error(`Anfrage fehlgeschlagen (HTTP ${res.status})`);
  }
  return (await res.json()) as T;
}

const enc = encodeURIComponent;

export const api = {
  collections: (tenant: string) =>
    request<CollectionInfo[]>(`/collections?tenant=${enc(tenant)}`),

  records: (tenant: string, collection: string) =>
    request<RecordItem[]>(`/collections/${enc(collection)}/records?tenant=${enc(tenant)}`),

  updateRecord: (collection: string, id: number, body: RecordPatch) =>
    request<RecordItem>(`/collections/${enc(collection)}/records/${id}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  clearRecords: (tenant: string) =>
    request<{ deleted: number }>(`/records?tenant=${enc(tenant)}`, { method: "DELETE" }),
};
