// Antworten der echten API (contract.json, erzeugt von tests/test_ui_contract.py).
// Die Zuweisungen prüfen beim Typecheck, dass jedes Pflichtfeld der Typen in api.ts in der Antwort
// vorkommt: Entfernt oder benennt das Backend ein Feld um, schlägt `npm run typecheck` fehl.
import type {
  AccountInfo, ApiKey, DryRunResult, AuditEntry, AuthConfig, Connector, ConnectorTemplate, Invite, JobDetail, JobPage, JobSummary, Me, Member,
  Limits, ModelInfo, Sample, Tenant, UseCase, UseCaseStats, UseCaseVersion,
} from "../api";
import { fail } from "./api-mock";
import contract from "./contract.json";

type RequiredKeys<T> = { [K in keyof T]-?: object extends Pick<T, K> ? never : K }[keyof T];
type HasKeys<T> = { [K in RequiredKeys<T>]: unknown };
const typed = <T,>(value: HasKeys<T>): T => structuredClone(value) as unknown as T;
const list = <T,>(value: HasKeys<T>[]): T[] => structuredClone(value) as unknown as T[];

type UseCaseListItem = UseCase & { categories: { key: string; label: string }[]; category_count: number; job_count: number };

export const fx = {
  authConfig: () => typed<AuthConfig>(contract["GET /auth/config"]),
  meAdmin: () => typed<Me>(contract["GET /auth/me (admin)"]),
  meSuperadmin: () => typed<Me>(contract["GET /auth/me (superadmin)"]),
  /** Wie der Admin, aber mit der Rolle Prüfer (die API liefert dieselbe Form) */
  meReviewer: (): Me => {
    const me = typed<Me>(contract["GET /auth/me (admin)"]);
    me.current_role = "reviewer";
    me.user.role = "reviewer";
    me.tenants = me.tenants.map((t) => ({ ...t, role: "reviewer" }));
    return me;
  },
  health: () => typed<{ status: string; version: string }>(contract["GET /health"]),
  models: () => list<ModelInfo>(contract["GET /models"]),
  useCases: () => list<UseCaseListItem>(contract["GET /usecases"]),
  useCase: () => typed<UseCase>(contract["GET /usecases/{id}"]),
  versions: () => list<UseCaseVersion>(contract["GET /usecases/{id}/versions"]),
  version1: () => typed<UseCaseVersion>(contract["GET /usecases/{id}/versions/{version}"]),
  stats: () => typed<UseCaseStats>(contract["GET /usecases/{id}/stats"]),
  samples: () => list<Sample>(contract["GET /usecases/{id}/samples"]),
  dryRun: () => typed<DryRunResult>(contract["POST /usecases/{id}/dry-run"]),
  jobs: () => typed<JobPage>(contract["GET /jobs"]),
  jobsOverview: () => typed<{ by_status: Record<string, number>; total: number }>(contract["GET /jobs/overview"]),
  job: () => typed<JobDetail>(contract["GET /jobs/{id}"]),
  review: () => list<JobSummary>(contract["GET /review"]),
  connectors: () => list<Connector>(contract["GET /connectors"]),
  connectorTemplates: () => list<ConnectorTemplate>(contract["GET /connectors/templates"]),
  createdApiKey: () => typed<ApiKey & { key: string }>(contract["POST /api-keys"]),
  apiKeys: () => list<ApiKey>(contract["GET /api-keys"]),
  members: () => list<Member>(contract["GET /members"]),
  createdInvite: () => typed<Invite>(contract["POST /invites"]),
  invites: () => list<Invite>(contract["GET /invites"]),
  limits: () => typed<Limits>(contract["GET /tenant/limits"]),
  demoCleared: () => contract["DELETE /demo-target/records"],
  audit: () => list<AuditEntry>(contract["GET /audit"]),
  account: () => typed<AccountInfo>(contract["GET /account"]),
  tenants: () => list<Tenant>(contract["GET /tenants"]),
};

/** Antworten, die jede Seite im Rahmen der App braucht (Anmeldung, Zähler im Menü) */
export function baseRoutes(me: Me | null = fx.meAdmin()) {
  return {
    "GET /auth/config": fx.authConfig(),
    "GET /auth/me": me ?? fail(401, { code: "not_authenticated", message: "Nicht angemeldet" }),
    "GET /jobs/overview": fx.jobsOverview(),
  };
}
