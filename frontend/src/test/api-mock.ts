// Nachbildung der API auf Ebene von fetch. Routen als "METHODE /pfad", Platzhalter mit ":name".
// Antworten kommen aus contract.json (echte API, siehe tests/test_ui_contract.py) oder aus dem Test.
import { vi } from "vitest";

export interface ApiRequest {
  method: string;
  path: string;
  params: Record<string, string>;
  query: URLSearchParams;
  body: unknown;
  headers: Record<string, string>;
}
export class Reply {
  constructor(public status: number, public body: unknown) {}
}
/** Fehlerantwort im Format von FastAPI: {"detail": ...} */
export const fail = (status: number, detail: unknown) => new Reply(status, { detail });

export type Handler = unknown | ((req: ApiRequest) => unknown | Reply | Promise<unknown | Reply>);
export type Routes = Record<string, Handler>;

let unhandled: string[] = [];
export const calls: ApiRequest[] = [];

export function resetApiMock() {
  unhandled = [];
  calls.length = 0;
}

export function assertAllHandled() {
  if (unhandled.length) {
    const list = unhandled.join(", ");
    unhandled = [];
    throw new Error(`Anfragen ohne nachgebildete Antwort: ${list}`);
  }
}

function match(pattern: string, path: string): Record<string, string> | null {
  const a = pattern.split("/"), b = path.split("/");
  if (a.length !== b.length) return null;
  const params: Record<string, string> = {};
  for (let i = 0; i < a.length; i++) {
    if (a[i].startsWith(":")) params[a[i].slice(1)] = decodeURIComponent(b[i]);
    else if (a[i] !== b[i]) return null;
  }
  return params;
}

const json = (status: number, body: unknown) =>
  new Response(body === undefined ? "" : JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });

/** Ersetzt fetch; spätere Routen mit gleichem Schlüssel überschreiben frühere. */
export function mockApi(routes: Routes) {
  const table = Object.entries(routes).map(([key, handler]) => {
    const [method, pattern] = key.split(" ");
    return { method, pattern, handler };
  });
  const fetchMock = vi.fn(async (input: RequestInfo | URL, init: RequestInit = {}) => {
    const url = new URL(String(input), "http://localhost");
    const method = (init.method ?? "GET").toUpperCase();
    const path = url.pathname.replace(/^\/api/, "");
    const body = typeof init.body === "string" ? JSON.parse(init.body) : undefined;
    const headers = Object.fromEntries(Object.entries((init.headers ?? {}) as Record<string, string>));
    for (const route of table) {
      if (route.method !== method) continue;
      const params = match(route.pattern, path);
      if (!params) continue;
      const req: ApiRequest = { method, path, params, query: url.searchParams, body, headers };
      calls.push(req);
      const result = route.handler instanceof Reply ? route.handler
        : typeof route.handler === "function" ? await (route.handler as (r: ApiRequest) => unknown)(req)
        : structuredClone(route.handler);
      return result instanceof Reply ? json(result.status, result.body) : json(200, result);
    }
    unhandled.push(`${method} ${path}`);
    return json(599, { detail: `Nicht nachgebildet: ${method} ${path}` });
  });
  vi.stubGlobal("fetch", fetchMock);
  return fetchMock;
}

/** Alle Aufrufe einer Route, z. B. requests("DELETE", "/api-keys/2") */
export function requests(method: string, path: string): ApiRequest[] {
  return calls.filter((c) => c.method === method && c.path === path);
}
