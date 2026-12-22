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

// Das Zielsystem liegt unter <Basis>/ziel/ im selben Container wie der Admin.
// Daten kommen ausschließlich über das Backend (<Basis>/api/demo-target), angemeldet über das Sitzungs-Cookie.
export const APP_BASE: string = import.meta.env.BASE_URL.replace(/ziel\/$/, "");
const API = `${APP_BASE}api`;
const BASE = `${API}/demo-target`;

export class HttpError extends Error {
  constructor(public status: number, public code?: string) {
    super(
      status === 401
        ? "Nicht angemeldet."
        : status === 403
          ? "Kein Zugriff auf diesen Mandanten."
          : `Anfrage fehlgeschlagen (HTTP ${status})`,
    );
  }
}

async function request<T>(url: string, init?: RequestInit): Promise<T> {
  const headers: Record<string, string> = { "X-Requested-With": "inbound-lab" };
  if (init?.body) headers["Content-Type"] = "application/json";
  const res = await fetch(url, { ...init, headers, credentials: "same-origin", referrerPolicy: "same-origin" });
  if (!res.ok) {
    let code: string | undefined;
    try {
      code = ((await res.json()) as { detail?: { code?: string } }).detail?.code;
    } catch {
      code = undefined;
    }
    throw new HttpError(res.status, code);
  }
  return (await res.json()) as T;
}

const enc = encodeURIComponent;
export const PAGE_SIZE = 100;

export interface TenantChoice {
  id: number;
  name: string;
  slug: string;
  is_sandbox?: boolean;
}

export interface Me {
  user: { email: string; name: string; is_superadmin: boolean };
  tenants: TenantChoice[];
  current_tenant: TenantChoice | null;
  terms: { required: boolean };
}

export const api = {
  me: () => request<Me>(`${API}/auth/me`),

  collections: (tenant: string) =>
    request<CollectionInfo[]>(`${BASE}/collections?tenant=${enc(tenant)}`),

  // Neueste Datensätze zuerst; das Backend liefert höchstens PAGE_SIZE je Abfrage
  records: (tenant: string, collection: string) =>
    request<RecordItem[]>(
      `${BASE}/collections/${enc(collection)}/records?tenant=${enc(tenant)}&limit=${PAGE_SIZE}`,
    ),

  updateRecord: (tenant: string, collection: string, id: number, body: RecordPatch) =>
    request<RecordItem>(`${BASE}/collections/${enc(collection)}/records/${id}?tenant=${enc(tenant)}`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),

  clearRecords: (tenant: string) =>
    request<{ deleted: number }>(`${BASE}/records?tenant=${enc(tenant)}`, { method: "DELETE" }),
};
