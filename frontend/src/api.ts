// API-Client und Typen. Alle Aufrufe laufen über /api (Proxy in Vite bzw. nginx).

const BASE = "/api";
const TOKEN_KEY = "ilab.token";
const TENANT_KEY = "ilab.tenant";

export type Role = "superadmin" | "admin" | "reviewer";
export type Priority = "low" | "medium" | "high" | "urgent";
export type JobStatus =
  | "queued" | "processing" | "needs_review" | "ready" | "delivering" | "delivered" | "rejected" | "failed";
export type DeliveryStatus = "pending" | "delivering" | "delivered" | "failed";
export type ConnectorType = "rest" | "webhook" | "demo";

export interface Tenant {
  id: number; name: string; slug: string; active: boolean;
  settings: { sender_name?: string; signature?: string; [k: string]: unknown };
  created_at: string;
}
export interface User {
  id: number; email: string; name: string; role: Role; tenant_id: number | null; active: boolean;
  created_at: string; last_login_at: string | null;
}
export interface Me { user: User; tenants: Tenant[]; current_tenant: Tenant | null }
export interface ApiKey {
  id: number; name: string; prefix: string; created_at: string; last_used_at: string | null; revoked_at: string | null;
}

// --- Use-Case-Profil (entspricht backend/app/usecases/config.py) ---
export type FieldType = "string" | "text" | "number" | "integer" | "boolean" | "date" | "enum" | "email" | "phone" | "list";
export type ListItemType = "string" | "number" | "integer" | "boolean" | "date" | "enum";
export type Operator = "eq" | "ne" | "gt" | "gte" | "lt" | "lte" | "in" | "not_in" | "contains" | "exists" | "missing";
export interface ListItemField { name: string; type: ListItemType; description?: string; enum_values?: string[] }
export interface FieldDef {
  name: string; label?: string; type: FieldType; required?: boolean; description?: string;
  enum_values?: string[]; item_fields?: ListItemField[]; example?: string | null;
}
export interface Condition { field: string; op: Operator; value?: unknown }
export interface PriorityRule { priority: Priority; when: Condition[]; note?: string }
export interface Category {
  key: string; label: string; description?: string; keywords?: string[]; fields?: FieldDef[];
  priority_rules?: PriorityRule[]; default_priority?: Priority; connector_ids?: number[];
  mapping?: Record<string, unknown> | null; review_threshold?: number | null; auto_deliver?: boolean;
  always_review?: boolean; followup_instructions?: string;
}
export interface UseCaseConfig {
  language?: string; domain?: string; prompt_hints?: string; default_model?: string | null;
  review_threshold?: number; common_fields?: FieldDef[]; categories: Category[];
  fallback_category?: string | null; priority_rules?: PriorityRule[];
  default_mapping?: Record<string, unknown> | null; sender_name?: string; signature?: string;
}
export interface UseCase {
  id: number; name: string; slug: string; description: string; active: boolean; current_version: number;
  created_at: string; updated_at: string; config?: UseCaseConfig;
}
export interface UseCaseVersion { id: number; version: number; note: string; created_by: number | null; created_at: string; config?: UseCaseConfig }
export interface Sample { title: string; subject: string; sender_name: string; sender_email: string; text: string }

// --- Ergebnis der Pipeline ---
export interface FieldResult {
  value: unknown; evidence: string | null; confidence: number | null; confidence_label: string;
  evidence_found: boolean; span: [number, number] | null; valid: boolean; error: string | null;
  required: boolean; corrected: boolean;
}
export interface AnalysisResult {
  text: string; category: string; category_label: string; classification_confidence: number;
  classification_reason: string; summary: string; fields: Record<string, FieldResult>;
  missing_fields: string[]; invalid_fields: string[]; confidence: number; priority: Priority;
  review_reasons: string[]; mapping_error?: string | null;
}
export interface DryRunResult {
  model_id: string; result: AnalysisResult; payload: Record<string, unknown> | null;
  mapping_error: string | null; mapping_context: Record<string, unknown>; usage?: Record<string, unknown>;
}

export interface Delivery {
  id: number; job_id: number; connector_id: number; status: DeliveryStatus; attempts: number;
  next_attempt_at: string | null; response_status: number | null; response_body: string | null;
  external_reference: string | null; last_error: string | null; idempotency_key: string;
  request_payload: Record<string, unknown> | null; created_at: string; delivered_at: string | null;
}
export interface JobSummary {
  id: number; use_case_id: number; use_case_version: number; status: JobStatus; source: string;
  subject: string | null; sender_email: string | null; sender_name: string | null; category: string | null;
  priority: Priority | null; confidence: number | null; summary: string | null; review_reasons: string[];
  missing_fields: string[]; model_id: string | null; attempts: number; error_message: string | null;
  created_at: string; completed_at: string | null; updated_at: string;
}
export interface JobDetail extends JobSummary {
  input_text: string; message_id: string | null; in_reply_to: string | null; result: AnalysisResult | null;
  payload: Record<string, unknown> | null; classification_confidence: number | null;
  llm_usage: Record<string, unknown> | null; reviewed_by: number | null; reviewed_at: string | null;
  deliveries: Delivery[];
}

export interface Connector {
  id: number; name: string; type: ConnectorType; config: Record<string, unknown>; secrets_set: string[];
  active: boolean; created_at: string; updated_at: string;
}
export interface ConnectorTypeInfo { config_schema: Record<string, unknown>; secrets: string[] }
export interface Mailbox {
  id: number; name: string; imap_host: string; imap_port: number; username: string; password_set: boolean;
  folder: string; use_case_id: number; model_id: string | null; active: boolean; poll_interval_seconds: number;
  last_polled_at: string | null; last_error: string | null;
}
export interface AuditEntry {
  id: number; tenant_id: number | null; user_id: number | null; actor: string; action: string;
  target_type: string | null; target_id: string | null; details: Record<string, unknown>; created_at: string;
}
export interface ModelInfo { model_id: string; display_name: string; provider: string; experimental: boolean; is_default: boolean }
export interface JobPage { items: JobSummary[]; has_more: boolean }

// --- Sitzung ---
export const session = {
  get token() { return localStorage.getItem(TOKEN_KEY); },
  set token(v: string | null) { v ? localStorage.setItem(TOKEN_KEY, v) : localStorage.removeItem(TOKEN_KEY); },
  get tenant() { return localStorage.getItem(TENANT_KEY); },
  set tenant(v: string | null) { v ? localStorage.setItem(TENANT_KEY, v) : localStorage.removeItem(TENANT_KEY); },
};

export class ApiError extends Error {
  constructor(public status: number, public detail: unknown) {
    super(ApiError.describe(status, detail));
  }
  static describe(status: number, detail: unknown): string {
    if (typeof detail === "string") return detail;
    if (Array.isArray(detail)) {
      return detail
        .map((d: any) => {
          const loc = Array.isArray(d.loc) ? d.loc.filter((x: unknown) => x !== "body").join(".") : d.loc;
          return loc ? `${loc}: ${d.msg}` : d.msg;
        })
        .join("\n");
    }
    if (detail && typeof detail === "object") {
      const d = detail as { message?: string; errors?: unknown[] };
      if (d.errors?.length) return `${d.message ?? "Ungültig"}\n${ApiError.describe(status, d.errors)}`;
      if (d.message) return d.message;
    }
    return `Fehler ${status}`;
  }
}

let onUnauthorized: () => void = () => {};
export function setUnauthorizedHandler(fn: () => void) { onUnauthorized = fn; }

export async function api<T = unknown>(path: string, options: { method?: string; body?: unknown; query?: Record<string, unknown> } = {}): Promise<T> {
  const headers: Record<string, string> = {};
  if (session.token) headers.Authorization = `Bearer ${session.token}`;
  if (session.tenant) headers["X-Tenant"] = session.tenant;
  if (options.body !== undefined) headers["Content-Type"] = "application/json";
  let url = BASE + path;
  if (options.query) {
    const params = new URLSearchParams();
    for (const [k, v] of Object.entries(options.query)) if (v !== undefined && v !== null && v !== "") params.set(k, String(v));
    const qs = params.toString();
    if (qs) url += `?${qs}`;
  }
  const response = await fetch(url, {
    method: options.method ?? (options.body !== undefined ? "POST" : "GET"),
    headers,
    body: options.body !== undefined ? JSON.stringify(options.body) : undefined,
  });
  if (response.status === 401 && path !== "/auth/login") onUnauthorized();
  const text = await response.text();
  const data = text ? JSON.parse(text) : null;
  if (!response.ok) throw new ApiError(response.status, data?.detail ?? data);
  return data as T;
}

export const get = <T,>(path: string, query?: Record<string, unknown>) => api<T>(path, { query });
export const post = <T,>(path: string, body: unknown = {}) => api<T>(path, { method: "POST", body });
export const patch = <T,>(path: string, body: unknown) => api<T>(path, { method: "PATCH", body });
export const put = <T,>(path: string, body: unknown) => api<T>(path, { method: "PUT", body });
export const del = <T,>(path: string) => api<T>(path, { method: "DELETE" });

// --- Anzeigehilfen ---
export const STATUS_LABEL: Record<string, string> = {
  queued: "Wartet", processing: "In Arbeit", needs_review: "Zur Prüfung", ready: "Bereit",
  delivering: "Wird zugestellt", delivered: "Zugestellt", rejected: "Abgelehnt", failed: "Fehlgeschlagen",
  pending: "Ausstehend",
};
export const PRIORITY_LABEL: Record<string, string> = { low: "Niedrig", medium: "Mittel", high: "Hoch", urgent: "Dringend" };
export const REASON_LABEL: Record<string, string> = {
  fallback_category: "Keine passende Kategorie",
  low_confidence: "Unsicher",
  missing_required: "Pflichtfeld fehlt",
  invalid_values: "Ungültiger Wert",
  always_review: "Immer prüfen",
  manual_approval: "Manuelle Freigabe",
  no_connector: "Kein Zielsystem",
  mapping_error: "Mapping-Fehler",
};
export const ROLE_LABEL: Record<Role, string> = { superadmin: "Superadmin", admin: "Admin", reviewer: "Prüfer" };

export function formatDate(value: string | null | undefined): string {
  if (!value) return "–";
  return new Date(value).toLocaleString("de-DE", { dateStyle: "short", timeStyle: "short" });
}
export function formatPercent(value: number | null | undefined): string {
  return value === null || value === undefined ? "–" : `${Math.round(value * 100)} %`;
}
export function formatValue(value: unknown): string {
  if (value === null || value === undefined || value === "") return "–";
  if (typeof value === "boolean") return value ? "ja" : "nein";
  if (typeof value === "object") return JSON.stringify(value);
  const day = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(value));
  return day ? `${day[3]}.${day[2]}.${day[1]}` : String(value);
}
