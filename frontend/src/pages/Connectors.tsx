import { useState } from "react";
import { get, patch, post, type Connector, type ConnectorCheck, type ConnectorTemplate, type ConnectorType } from "../api";
import { SkeletonList } from "../components/motion";
import { AsyncButton, useAsyncSubmit } from "../components/motion";
import { Alert, Empty, Json, Loading, Modal, PageHead, useAction, useLoad } from "../components/ui";
import { TemplateForm, TemplatePicker, checkText, templateOf } from "./ConnectorTemplates";

type AuthType = "none" | "bearer" | "basic" | "api_key" | "oauth2_client_credentials";
type Method = "POST" | "PUT" | "PATCH";
type Cfg = Record<string, unknown>;

interface TestResult {
  ok: boolean;
  status_code?: number;
  body?: unknown;
  reference?: string | null;
  error?: string;
}

const TYPE_LABEL: Record<ConnectorType, string> = { rest: "REST-API", webhook: "Webhook", demo: "Demo-System" };
const TYPE_KIND: Record<ConnectorType, string> = { rest: "te", webhook: "vi", demo: "" };
const AUTH_LABEL: Record<AuthType, string> = {
  none: "Keine",
  bearer: "Bearer-Token",
  basic: "Basic (Benutzer und Passwort)",
  api_key: "API-Key im Header",
  oauth2_client_credentials: "OAuth2 (Client Credentials)",
};
const AUTH_TYPES = Object.keys(AUTH_LABEL) as AuthType[];
const SECRET_FOR_AUTH: Record<AuthType, string | null> = {
  none: null,
  bearer: "token",
  basic: "password",
  api_key: "api_key",
  oauth2_client_credentials: "client_secret",
};
const SECRET_LABEL: Record<string, string> = {
  token: "Token",
  password: "Passwort",
  api_key: "API-Key",
  client_secret: "Client-Secret",
  signing_secret: "Signing-Secret",
};

interface Form {
  name: string;
  type: ConnectorType;
  active: boolean;
  // demo
  collection: string;
  // webhook und rest
  url: string;
  event: string;
  timeoutSeconds: string;
  headers: string;
  // rest
  method: Method;
  successCodes: string;
  referencePath: string;
  authType: AuthType;
  authUsername: string;
  authHeaderName: string;
  authTokenUrl: string;
  authClientId: string;
  authScope: string;
}

const EMPTY_FORM: Form = {
  name: "",
  type: "rest",
  active: true,
  collection: "",
  url: "",
  event: "case.created",
  timeoutSeconds: "15",
  headers: "{}",
  method: "POST",
  successCodes: "200, 201, 202, 204",
  referencePath: "",
  authType: "none",
  authUsername: "",
  authHeaderName: "X-API-Key",
  authTokenUrl: "",
  authClientId: "",
  authScope: "",
};

const str = (v: unknown): string => (v === undefined || v === null ? "" : String(v));
const isObj = (v: unknown): v is Cfg => typeof v === "object" && v !== null && !Array.isArray(v);

/** Übernimmt die Konfiguration in die Formularfelder; base liefert Name, Typ und Aktiv. */
function formFromConfig(base: Form, cfg: Cfg): Form {
  const auth: Cfg = isObj(cfg.auth) ? cfg.auth : {};
  return {
    ...base,
    collection: str(cfg.collection),
    url: str(cfg.url),
    event: str(cfg.event) || "case.created",
    timeoutSeconds: cfg.timeout_seconds === undefined ? "15" : str(cfg.timeout_seconds),
    headers: JSON.stringify(isObj(cfg.headers) ? cfg.headers : {}, null, 2),
    method: (["POST", "PUT", "PATCH"].includes(str(cfg.method)) ? cfg.method : "POST") as Method,
    successCodes: Array.isArray(cfg.success_codes) ? cfg.success_codes.join(", ") : "200, 201, 202, 204",
    referencePath: str(cfg.reference_path),
    authType: (str(auth.type) || "none") as AuthType,
    authUsername: str(auth.username),
    authHeaderName: str(auth.header_name) || "X-API-Key",
    authTokenUrl: str(auth.token_url),
    authClientId: str(auth.client_id),
    authScope: str(auth.scope),
  };
}

/** Baut das Konfigurations-Objekt aus den Feldern (Felder entsprechen den Pydantic-Modellen in http.py). */
function buildConfig(f: Form): { config: Cfg; error?: string } {
  if (f.type === "demo") return { config: { collection: f.collection.trim() } };

  let headers: Cfg = {};
  let error: string | undefined;
  try {
    const parsed: unknown = f.headers.trim() ? JSON.parse(f.headers) : {};
    if (!isObj(parsed)) throw new Error("kein Objekt");
    headers = parsed;
  } catch {
    error = 'Header müssen ein JSON-Objekt sein, z. B. {"X-Team": "ops"}';
  }
  const timeout = Number(f.timeoutSeconds);

  if (f.type === "webhook") {
    return {
      config: { url: f.url.trim(), event: f.event.trim(), headers, timeout_seconds: timeout },
      error,
    };
  }

  const auth: Cfg = { type: f.authType };
  if (f.authType === "basic" && f.authUsername.trim()) auth.username = f.authUsername.trim();
  if (f.authType === "api_key") auth.header_name = f.authHeaderName.trim() || "X-API-Key";
  if (f.authType === "oauth2_client_credentials") {
    if (f.authTokenUrl.trim()) auth.token_url = f.authTokenUrl.trim();
    if (f.authClientId.trim()) auth.client_id = f.authClientId.trim();
    if (f.authScope.trim()) auth.scope = f.authScope.trim();
  }
  const config: Cfg = {
    url: f.url.trim(),
    method: f.method,
    headers,
    auth,
    success_codes: f.successCodes.split(",").map((c) => c.trim()).filter(Boolean).map(Number),
    timeout_seconds: timeout,
  };
  if (f.referencePath.trim()) config.reference_path = f.referencePath.trim();
  return { config, error };
}

const configJson = (f: Form): string => JSON.stringify(buildConfig(f).config, null, 2);

/** Welches Geheimnis das aktuelle Formular verlangt (oder null). */
function secretKeyFor(f: Form): string | null {
  if (f.type === "webhook") return "signing_secret";
  if (f.type === "rest") return SECRET_FOR_AUTH[f.authType];
  return null;
}

function targetOf(c: Connector): string {
  const cfg = c.config as Cfg;
  if (c.type === "demo") return `Sammlung ${str(cfg.collection) || "–"}`;
  if (cfg.url_secret) return "Adresse verschlüsselt gespeichert";
  return str(cfg.url) || "–";
}

type TemplateDialog = { step: "pick" } | { step: "form"; template: ConnectorTemplate; connector: Connector | null };

export default function Connectors() {
  const list = useLoad(() => get<Connector[]>("/connectors"), []);
  const templates = useLoad(() => get<ConnectorTemplate[]>("/connectors/templates"), []);
  const testRun = useAction();
  const [editing, setEditing] = useState<Connector | "new" | null>(null);
  const [fromTemplate, setFromTemplate] = useState<TemplateDialog | null>(null);
  const [testing, setTesting] = useState<{ name: string; result: TestResult } | null>(null);
  const [checked, setChecked] = useState<{ name: string; result: ConnectorCheck } | null>(null);

  const runTest = async (c: Connector) => {
    const result = await testRun.run(() => post<TestResult>(`/connectors/${c.id}/test`, {}));
    if (result) setTesting({ name: c.name, result });
  };
  const runCheck = async (c: Connector) => {
    const result = await testRun.run(() => post<ConnectorCheck>(`/connectors/${c.id}/check`, {}));
    if (result) setChecked({ name: c.name, result });
  };
  const edit = (c: Connector) => {
    const template = templateOf(c, templates.data);
    if (template) setFromTemplate({ step: "form", template, connector: c });
    else setEditing(c);
  };

  return (
    <>
      <PageHead
        title="Zielsysteme"
        sub="Wohin ausgelesene Vorgänge gehen: aus einer Vorlage, eigenes System per REST oder Webhook, oder das Demo-System."
      >
        <button className="btn ghost" onClick={() => setEditing("new")}>Neues Zielsystem</button>
        <button className="btn" onClick={() => setFromTemplate({ step: "pick" })} disabled={!templates.data}>Aus Vorlage anlegen</button>
      </PageHead>

      <Alert>{list.error}</Alert>
      <Alert>{testRun.error}</Alert>
      {list.loading && !list.data && <Loading what="Zielsysteme" skeleton={<SkeletonList items={3} />} />}
      {list.data && list.data.length === 0 && <div className="card"><Empty title="Noch kein Zielsystem">Lege fest, wohin fertige Vorgänge gehen.</Empty></div>}

      {list.data && list.data.length > 0 && (
        <div className="card flat">
          <table>
            <thead>
              <tr>
                <th>Name</th>
                <th>Typ</th>
                <th>Ziel</th>
                <th>Geheimnisse</th>
                <th>Aktiv</th>
                <th>Aktionen</th>
              </tr>
            </thead>
            <tbody>
              {list.data.map((c) => {
                const template = templateOf(c, templates.data);
                return (
                <tr key={c.id}>
                  <td><b>{c.name}</b></td>
                  <td>
                    <span className="row" style={{ gap: 4 }}>
                      <span className={`badge ${TYPE_KIND[c.type]}`}>{TYPE_LABEL[c.type]}</span>
                      {template && <span className="badge" title="Aus Vorlage angelegt">{template.name}</span>}
                    </span>
                  </td>
                  <td className="small">{targetOf(c)}</td>
                  <td>
                    {c.secrets_set.length > 0 ? (
                      <span className="row" style={{ gap: 4 }}>
                        {c.secrets_set.map((n) => <span key={n} className="badge">{n}</span>)}
                      </span>
                    ) : (
                      <span className="faint">–</span>
                    )}
                  </td>
                  <td><span className={`badge ${c.active ? "ok" : ""}`}>{c.active ? "Ja" : "Nein"}</span></td>
                  <td>
                    <div className="row">
                      {template ? (
                        <AsyncButton className="btn ghost small" action={testRun} onClick={() => runCheck(c)} pendingLabel="Wird getestet …" successLabel="Getestet">Verbindung testen</AsyncButton>
                      ) : (
                        <AsyncButton className="btn ghost small" action={testRun} onClick={() => runTest(c)} pendingLabel="Wird getestet …" successLabel="Getestet">Testen</AsyncButton>
                      )}
                      <button className="btn ghost small" onClick={() => edit(c)}>Bearbeiten</button>
                    </div>
                  </td>
                </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      <div className="card" style={{ marginTop: 20 }}>
        <h3>Webhook-Signatur prüfen</h3>
        <p className="small muted" style={{ marginTop: 6 }}>
          Ist für einen Webhook ein Signing-Secret hinterlegt, trägt jede Zustellung zwei Header: <code>X-Inbound-Signature</code> mit
          dem Wert „sha256=“ plus HMAC-SHA256 über <code>Zeitstempel + "." + Body</code> (Schlüssel ist das Secret), und{" "}
          <code>X-Inbound-Timestamp</code> mit dem Zeitstempel in Sekunden.
        </p>
        <a className="small" href="https://github.com/FrederikBrinkmann/LLM-Adapter-Pipeline/blob/main/docs/webhook.md" target="_blank" rel="noreferrer">Details: docs/webhook.md</a>
      </div>

      {editing && (
        <Modal
          wide
          title={editing === "new" ? "Neues Zielsystem" : "Zielsystem bearbeiten"}
          onClose={() => setEditing(null)}
        >
          <ConnectorForm
            connector={editing === "new" ? null : editing}
            onCancel={() => setEditing(null)}
            onDone={() => {
              setEditing(null);
              list.reload();
            }}
          />
        </Modal>
      )}

      {fromTemplate && templates.data && (
        <Modal
          wide
          title={fromTemplate.step === "pick" ? "Aus Vorlage anlegen"
            : `${fromTemplate.template.name} ${fromTemplate.connector ? "bearbeiten" : "einrichten"}`}
          onClose={() => setFromTemplate(null)}
        >
          {fromTemplate.step === "pick" ? (
            <TemplatePicker templates={templates.data} onPick={(template) => setFromTemplate({ step: "form", template, connector: null })} />
          ) : (
            <TemplateForm
              template={fromTemplate.template}
              connector={fromTemplate.connector}
              onBack={() => setFromTemplate(fromTemplate.connector ? null : { step: "pick" })}
              onDone={() => {
                setFromTemplate(null);
                list.reload();
              }}
            />
          )}
        </Modal>
      )}

      {checked && (
        <Modal title={`Verbindung: ${checked.name}`} onClose={() => setChecked(null)}>
          <div className="stack">
            <span className={`badge ${checked.result.ok ? "ok" : "err"}`} style={{ alignSelf: "flex-start" }}>
              <span className="dot" />
              {checked.result.ok ? "Erfolgreich" : "Fehlgeschlagen"}
            </span>
            <p>{checkText(checked.result)}</p>
            <p className="small faint">
              {checked.result.mode === "check"
                ? "Geprüft wurde nur die Anmeldung; angelegt wurde nichts."
                : "Ein Testvorgang wurde gesendet. Die Antwort des Zielsystems wird nicht angezeigt."}
            </p>
          </div>
        </Modal>
      )}

      {testing && (
        <Modal wide title={`Test: ${testing.name}`} onClose={() => setTesting(null)}>
          <div className="row">
            <span className={`badge ${testing.result.ok ? "ok" : "err"}`}>
              <span className="dot" />
              {testing.result.ok ? "Erfolgreich" : "Fehlgeschlagen"}
            </span>
          </div>
          <dl className="kv">
            <dt>HTTP-Status</dt>
            <dd>{testing.result.status_code ?? "–"}</dd>
            <dt>Referenz</dt>
            <dd>{testing.result.reference ?? "–"}</dd>
            <dt>Fehler</dt>
            <dd>{testing.result.error ?? "–"}</dd>
          </dl>
          <div className="section-title">Antwort</div>
          <Json value={testing.result.body ?? null} />
        </Modal>
      )}
    </>
  );
}

function ConnectorForm({ connector, onDone, onCancel }: {
  connector: Connector | null;
  onDone: () => void;
  onCancel: () => void;
}) {
  const [initial] = useState<Form>(() =>
    connector
      ? formFromConfig({ ...EMPTY_FORM, name: connector.name, type: connector.type, active: connector.active }, connector.config as Cfg)
      : EMPTY_FORM,
  );
  const [form, setForm] = useState<Form>(initial);
  const [json, setJson] = useState(() => configJson(initial));
  const [jsonError, setJsonError] = useState<string | null>(null);
  // Gültiges JSON aus dem Erweitert-Feld ersetzt die Konfiguration beim Speichern.
  const [override, setOverride] = useState<Cfg | null>(null);
  const [secretValue, setSecretValue] = useState("");
  const [secretRemove, setSecretRemove] = useState(false);
  const save = useAction();

  const isNew = !connector;
  const secretKey = secretKeyFor(form);
  const secretSet = !!connector && !!secretKey && connector.secrets_set.includes(secretKey);

  const update = (patchForm: Partial<Form>) => {
    const next = { ...form, ...patchForm };
    setForm(next);
    if (secretKeyFor(next) !== secretKey) {
      setSecretValue("");
      setSecretRemove(false);
    }
    if (Object.keys(patchForm).some((k) => k !== "name" && k !== "active")) {
      setJson(configJson(next));
      setJsonError(null);
      setOverride(null);
    }
  };

  const onJsonChange = (text: string) => {
    setJson(text);
    try {
      const parsed: unknown = JSON.parse(text);
      if (!isObj(parsed)) throw new Error("kein Objekt");
      setOverride(parsed);
      setForm(formFromConfig(form, parsed));
      setJsonError(null);
    } catch {
      setOverride(null);
      setJsonError("Kein gültiges JSON-Objekt");
    }
  };

  const submit = async () => {
    if (jsonError) {
      save.setError(jsonError);
      return;
    }
    const built = buildConfig(form);
    if (!override && built.error) {
      save.setError(built.error);
      return;
    }
    const config = override ?? built.config;

    const secrets: Record<string, string | null> = {};
    if (secretKey) {
      if (secretValue) secrets[secretKey] = secretValue;
      else if (secretRemove) secrets[secretKey] = null;
    }
    const secretsBody = Object.keys(secrets).length > 0 ? { secrets } : {};

    const result = await save.run(async () => {
      if (connector) {
        return patch<Connector>(`/connectors/${connector.id}`, {
          name: form.name.trim(),
          config,
          active: form.active,
          ...secretsBody,
        });
      }
      const created = await post<Connector>("/connectors", {
        name: form.name.trim(),
        type: form.type,
        config,
        ...secretsBody,
      });
      // Der Create-Endpunkt kennt kein active; deshalb bei Bedarf nachziehen.
      return form.active ? created : patch<Connector>(`/connectors/${created.id}`, { active: false });
    });
    if (result) onDone();
  };
  const submitting = useAsyncSubmit(submit, save);

  const secretField = secretKey ? (
    <div className="stack tight">
      <label className="field">
        {SECRET_LABEL[secretKey] ?? secretKey}
        <input
          type="password"
          autoComplete="new-password"
          value={secretValue}
          onChange={(e) => setSecretValue(e.target.value)}
          placeholder={secretSet ? "gesetzt – leer lassen zum Behalten" : ""}
        />
      </label>
      {secretSet && (
        <label className="check small">
          <input type="checkbox" checked={secretRemove} onChange={(e) => setSecretRemove(e.target.checked)} />
          entfernen
        </label>
      )}
    </div>
  ) : null;

  return (
    <form className="stack" onSubmit={submitting.onSubmit}>
      <div className="grid2">
        <label className="field">
          Typ
          <select
            value={form.type}
            disabled={!isNew}
            onChange={(e) => update({ type: e.target.value as ConnectorType })}
          >
            <option value="rest">REST-API</option>
            <option value="webhook">Webhook</option>
            <option value="demo">Demo-System</option>
          </select>
          {!isNew && <span className="hint">Der Typ lässt sich nachträglich nicht ändern.</span>}
        </label>
        <label className="field">
          Name
          <input value={form.name} minLength={2} required onChange={(e) => update({ name: e.target.value })} />
        </label>
      </div>

      {form.type === "demo" && (
        <label className="field">
          Collection
          <input
            value={form.collection}
            placeholder="z. B. vorgaenge"
            required
            onChange={(e) => update({ collection: e.target.value })}
          />
          <span className="hint">Kleinbuchstaben, Ziffern und Unterstrich, 2 bis 41 Zeichen</span>
        </label>
      )}

      {form.type === "webhook" && (
        <>
          <label className="field">
            Ziel-URL
            <input type="url" value={form.url} required placeholder="https://" onChange={(e) => update({ url: e.target.value })} />
          </label>
          <div className="grid2">
            <label className="field">
              Event
              <input value={form.event} onChange={(e) => update({ event: e.target.value })} />
            </label>
            <label className="field">
              Timeout in Sekunden
              <input
                type="number"
                min={1}
                max={120}
                step="any"
                value={form.timeoutSeconds}
                onChange={(e) => update({ timeoutSeconds: e.target.value })}
              />
            </label>
          </div>
          <label className="field">
            Zusätzliche Header (JSON-Objekt)
            <textarea className="code" rows={3} value={form.headers} onChange={(e) => update({ headers: e.target.value })} />
          </label>
          {secretField}
        </>
      )}

      {form.type === "rest" && (
        <>
          <div className="grid2">
            <label className="field">
              Methode
              <select value={form.method} onChange={(e) => update({ method: e.target.value as Method })}>
                <option value="POST">POST</option>
                <option value="PUT">PUT</option>
                <option value="PATCH">PATCH</option>
              </select>
            </label>
            <label className="field">
              Timeout in Sekunden
              <input
                type="number"
                min={1}
                max={120}
                step="any"
                value={form.timeoutSeconds}
                onChange={(e) => update({ timeoutSeconds: e.target.value })}
              />
            </label>
          </div>
          <label className="field">
            URL
            <input type="url" value={form.url} required placeholder="https://" onChange={(e) => update({ url: e.target.value })} />
          </label>
          <div className="grid2">
            <label className="field">
              Erfolgscodes
              <input value={form.successCodes} onChange={(e) => update({ successCodes: e.target.value })} />
              <span className="hint">kommagetrennt</span>
            </label>
            <label className="field">
              Referenz-Pfad
              <input value={form.referencePath} placeholder="data.id" onChange={(e) => update({ referencePath: e.target.value })} />
              <span className="hint">Pfad zur ID in der Antwort (optional)</span>
            </label>
          </div>
          <label className="field">
            Header (JSON-Objekt)
            <textarea className="code" rows={3} value={form.headers} onChange={(e) => update({ headers: e.target.value })} />
          </label>

          <label className="field">
            Authentifizierung
            <select value={form.authType} onChange={(e) => update({ authType: e.target.value as AuthType })}>
              {AUTH_TYPES.map((t) => <option key={t} value={t}>{AUTH_LABEL[t]}</option>)}
            </select>
          </label>
          {form.authType === "basic" && (
            <label className="field">
              Benutzername
              <input value={form.authUsername} onChange={(e) => update({ authUsername: e.target.value })} />
            </label>
          )}
          {form.authType === "api_key" && (
            <label className="field">
              Header-Name
              <input value={form.authHeaderName} onChange={(e) => update({ authHeaderName: e.target.value })} />
            </label>
          )}
          {form.authType === "oauth2_client_credentials" && (
            <>
              <label className="field">
                Token-URL
                <input type="url" value={form.authTokenUrl} onChange={(e) => update({ authTokenUrl: e.target.value })} />
              </label>
              <div className="grid2">
                <label className="field">
                  Client-ID
                  <input value={form.authClientId} onChange={(e) => update({ authClientId: e.target.value })} />
                </label>
                <label className="field">
                  Scope
                  <input value={form.authScope} onChange={(e) => update({ authScope: e.target.value })} />
                </label>
              </div>
            </>
          )}
          {secretField}
        </>
      )}

      <label className="check">
        <input type="checkbox" checked={form.active} onChange={(e) => update({ active: e.target.checked })} />
        Aktiv
      </label>

      <details>
        <summary className="small muted" style={{ cursor: "pointer" }}>Erweitert (JSON)</summary>
        <div className="stack tight" style={{ marginTop: 10 }}>
          <textarea
            className="code"
            rows={12}
            spellCheck={false}
            value={json}
            onChange={(e) => onJsonChange(e.target.value)}
          />
          <Alert>{jsonError}</Alert>
          <span className="faint small">
            Gültiges JSON ersetzt beim Speichern die Konfiguration. Geheimnisse gehören nicht in dieses Feld.
          </span>
        </div>
      </details>

      <Alert>{save.error}</Alert>
      <div className="row end">
        <button type="button" className="btn ghost" onClick={onCancel}>Abbrechen</button>
        <AsyncButton type="submit" control={submitting.control} action={save} pendingLabel="Wird gespeichert …" successLabel="Gespeichert">Speichern</AsyncButton>
      </div>
    </form>
  );
}
