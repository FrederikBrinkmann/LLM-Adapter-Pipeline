import { useState } from "react";
import { patch, post, type Connector, type ConnectorCheck, type ConnectorTemplate, type TemplateField } from "../api";
import { AsyncButton, useAsyncSubmit } from "../components/motion";
import { Alert, useAction } from "../components/ui";

type Values = Record<string, unknown>;

/** Vorlage, aus der ein Zielsystem stammt (config.template.id), oder null. */
export function templateOf(c: Connector, templates: ConnectorTemplate[] | null | undefined): ConnectorTemplate | null {
  const ref = (c.config as { template?: { id?: string } | null }).template;
  if (!ref?.id) return null;
  return templates?.find((t) => t.id === ref.id) ?? null;
}

function initialValues(template: ConnectorTemplate, connector: Connector | null): Values {
  const stored = (connector?.config as { template?: { values?: Values } } | undefined)?.template?.values ?? {};
  const out: Values = {};
  for (const f of template.fields) {
    const value = f.key in stored ? stored[f.key] : f.default;
    out[f.key] = f.kind === "bool" ? Boolean(value) : value ?? "";
  }
  return out;
}

/** Karten zur Auswahl, ohne Logos: nur Name, Art und Kurzbeschreibung. */
export function TemplatePicker({ templates, onPick }: { templates: ConnectorTemplate[]; onPick: (t: ConnectorTemplate) => void }) {
  return (
    <div className="stack">
      <p className="small muted">
        Vorlagen füllen Adresse, Anmeldung und Verbindungstest vor. Freigaben bleiben immer in Inbound Lab.
      </p>
      <ul className="tpl-grid" aria-label="Vorlagen">
        {templates.map((t) => (
          <li key={t.id}>
            <button type="button" className="tpl-card" onClick={() => onPick(t)} aria-describedby={`tpl-${t.id}-sum`}>
              <span className="tpl-group">{t.group}</span>
              <span className="tpl-name">{t.name}</span>
              <span className="tpl-sum" id={`tpl-${t.id}-sum`}>{t.summary}</span>
              {t.four_eyes && <span className="badge warn">Vier Augen bei Hochrisiko</span>}
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

function FieldInput({ field, value, onChange }: { field: TemplateField; value: unknown; onChange: (v: unknown) => void }) {
  const hint = <span className="hint">{field.help}</span>;
  if (field.kind === "bool") {
    return (
      <div className="stack tight">
        <label className="check">
          <input type="checkbox" checked={Boolean(value)} onChange={(e) => onChange(e.target.checked)} />
          {field.label}
        </label>
        <span className="hint small">{field.help}</span>
      </div>
    );
  }
  if (field.kind === "select") {
    return (
      <label className="field">
        {field.label}
        <select
          value={String(value ?? "")}
          required={field.required}
          onChange={(e) => {
            const choice = field.choices.find((c) => String(c.value) === e.target.value);
            onChange(choice ? choice.value : e.target.value);
          }}
        >
          {field.choices.map((c) => <option key={String(c.value)} value={String(c.value)}>{c.label}</option>)}
        </select>
        {hint}
      </label>
    );
  }
  const type = field.kind === "url" ? "url" : field.kind === "email" ? "email" : field.kind === "number" ? "number" : "text";
  return (
    <label className="field">
      {field.label}
      <input
        type={type}
        value={String(value ?? "")}
        required={field.required}
        placeholder={field.placeholder || undefined}
        spellCheck={field.kind === "field" ? false : undefined}
        onChange={(e) => onChange(field.kind === "number" ? Number(e.target.value) : e.target.value)}
      />
      {hint}
    </label>
  );
}

/** Ergebnis eines Verbindungstests in einem Satz. */
export function checkText(result: ConnectorCheck): string {
  if (result.ok) return `${result.message ?? "Verbindung in Ordnung"} (HTTP ${result.status_code ?? "–"})`;
  const wait = result.retry_after ? ` Neuer Versuch frühestens in ${Math.ceil(result.retry_after)} s.` : "";
  return `${result.error ?? "Test fehlgeschlagen"}.${wait}`.replace("..", ".");
}

/** Formular einer Vorlage: Anlegen (connector null) oder Ändern. */
export function TemplateForm({ template, connector, onDone, onBack }: {
  template: ConnectorTemplate;
  connector: Connector | null;
  onDone: () => void;
  onBack: () => void;
}) {
  const [name, setName] = useState(connector?.name ?? template.name);
  const [active, setActive] = useState(connector?.active ?? true);
  const [values, setValues] = useState<Values>(() => initialValues(template, connector));
  const [secrets, setSecrets] = useState<Record<string, string>>({});
  const [check, setCheck] = useState<ConnectorCheck | null>(null);
  const save = useAction();
  const checking = useAction();

  const submit = async () => {
    const filled = Object.fromEntries(Object.entries(secrets).filter(([, v]) => v.trim()));
    const result = await save.run(() =>
      connector
        ? patch<Connector>(`/connectors/${connector.id}/template`, { name: name.trim(), values, secrets: filled, active })
        : post<Connector>("/connectors/from-template", { template: template.id, name: name.trim(), values, secrets: filled, active }),
    );
    if (result) onDone();
  };
  const submitting = useAsyncSubmit(submit, save);

  const runCheck = async () => {
    if (!connector) return;
    setCheck(null);
    const result = await checking.run(() => post<ConnectorCheck>(`/connectors/${connector.id}/check`, {}));
    if (result) setCheck(result);
  };

  return (
    <form className="stack" onSubmit={submitting.onSubmit} aria-label={`${template.name} einrichten`}>
      <p className="small muted">{template.summary}</p>
      <div className="tpl-facts small">
        <div>
          <b>Überträgt</b>
          <ul>{template.sends.map((s) => <li key={s}>{s}</li>)}</ul>
        </div>
        <div>
          <b>Anmeldung</b>
          <p>{template.auth}</p>
          <b>Verbindungstest</b>
          <p>{template.check}</p>
        </div>
      </div>
      {template.notes.length > 0 && (
        <Alert kind={template.four_eyes ? "warn" : "info"}>
          <ul className="tpl-notes">{template.notes.map((n) => <li key={n}>{n}</li>)}</ul>
        </Alert>
      )}

      <label className="field">
        Name
        <input value={name} minLength={2} required onChange={(e) => setName(e.target.value)} />
        <span className="hint">So erscheint das Zielsystem in Use-Cases und Zustellungen.</span>
      </label>

      {template.fields.map((f) => (
        <FieldInput key={f.key} field={f} value={values[f.key]} onChange={(v) => setValues((cur) => ({ ...cur, [f.key]: v }))} />
      ))}

      {template.secrets.map((s) => {
        const isSet = !!connector?.secrets_set.includes(s.key);
        return (
          <label className="field" key={s.key}>
            {s.label}
            <input
              type="password"
              autoComplete="new-password"
              spellCheck={false}
              value={secrets[s.key] ?? ""}
              required={s.required && !isSet}
              placeholder={isSet ? "gesetzt – leer lassen zum Behalten" : s.kind === "url" ? "https://" : ""}
              onChange={(e) => setSecrets((cur) => ({ ...cur, [s.key]: e.target.value }))}
            />
            <span className="hint">{s.help} Wird verschlüsselt gespeichert und nie wieder angezeigt.</span>
          </label>
        );
      })}

      <label className="check">
        <input type="checkbox" checked={active} onChange={(e) => setActive(e.target.checked)} />
        Aktiv
      </label>

      {connector && (
        <div className="row">
          <AsyncButton className="btn ghost" action={checking} onClick={runCheck} pendingLabel="Wird getestet …" successLabel="Getestet">
            Verbindung testen
          </AsyncButton>
          <span className="faint small">Testet die gespeicherten Angaben.</span>
        </div>
      )}
      <Alert>{checking.error}</Alert>
      {check && <Alert kind={check.ok ? "ok" : undefined}>{checkText(check)}</Alert>}

      <Alert>{save.error}</Alert>
      <div className="row between">
        <button type="button" className="btn ghost" onClick={onBack}>{connector ? "Abbrechen" : "Andere Vorlage"}</button>
        <AsyncButton type="submit" control={submitting.control} action={save} pendingLabel="Wird gespeichert …" successLabel="Gespeichert">
          Speichern
        </AsyncButton>
      </div>
    </form>
  );
}
