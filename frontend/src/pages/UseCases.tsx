import { useState, type FormEvent } from "react";
import { Link, useNavigate } from "react-router-dom";
import { formatDate, get, post, type UseCase, type UseCaseConfig } from "../api";
import { useAuth } from "../auth";
import { SkeletonTable } from "../components/motion";
import { AsyncButton, useAsyncSubmit } from "../components/motion";
import { Alert, Empty, Field, Loading, Modal, PageHead, useAction, useLoad } from "../components/ui";
import { checkName } from "../validation";

export const BLANK_CONFIG: UseCaseConfig = {
  language: "de",
  domain: "",
  prompt_hints: "",
  review_threshold: 0.8,
  common_fields: [
    { name: "name", label: "Name des Absenders", type: "string" },
    { name: "email", label: "E-Mail", type: "email" },
  ],
  categories: [
    { key: "anfrage", label: "Anfrage", description: "Allgemeine Anfrage", fields: [{ name: "anliegen", label: "Anliegen", type: "text", required: true }] },
    { key: "sonstiges", label: "Sonstiges", description: "Passt zu keiner anderen Kategorie", fields: [], auto_deliver: false },
  ],
  fallback_category: "sonstiges",
  priority_rules: [],
  default_mapping: null,
};

export default function UseCases() {
  const { tenant } = useAuth();
  const navigate = useNavigate();
  const { data, error } = useLoad(() => get<UseCase[]>("/usecases"), [tenant?.id]);
  const [creating, setCreating] = useState(false);

  return (
    <>
      <PageHead title="Anwendungsfälle" sub="Ein Anwendungsfall legt fest, welche Mails erkannt werden, welche Angaben daraus ausgelesen werden und wohin das Ergebnis geht.">
        <button className="btn" onClick={() => setCreating(true)}>Neuer Anwendungsfall</button>
      </PageHead>
      <Alert>{error}</Alert>
      <div className="card flat">
        {!data ? !error && <Loading what="Anwendungsfälle" skeleton={<SkeletonTable rows={3} cols={5} />} /> : data.length === 0 ? (
          <Empty title="Noch kein Anwendungsfall" action={<button className="btn" onClick={() => setCreating(true)}>Ersten Anwendungsfall anlegen</button>}>
            Zum Beispiel Schadenmeldungen, Bestellungen oder Kundenanfragen.
          </Empty>
        ) : (
          <table>
            <caption className="sr-only">Anwendungsfälle</caption>
            <thead><tr><th>Name</th><th>Kürzel</th><th>Version</th><th>Status</th><th>Geändert</th><th><span className="sr-only">Aktionen</span></th></tr></thead>
            <tbody>
              {data.map((u) => (
                <tr key={u.id} className="click" onClick={() => navigate(`/usecases/${u.id}`)}>
                  <td><Link to={`/usecases/${u.id}`} className="title" style={{ color: "inherit", fontWeight: 650 }} onClick={(e) => e.stopPropagation()}>{u.name}</Link><div className="small muted">{u.description}</div></td>
                  <td className="mono">{u.slug}</td>
                  <td>v{u.current_version}</td>
                  <td>{u.active ? <span className="badge ok">aktiv</span> : <span className="badge">pausiert</span>}</td>
                  <td className="small">{formatDate(u.updated_at)}</td>
                  <td style={{ textAlign: "right" }} onClick={(e) => e.stopPropagation()}>
                    <Link className="btn ghost small" to={`/playground?usecase=${u.id}`} aria-label={`${u.name} ausprobieren`}>Ausprobieren</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {creating && <CreateModal templates={data ?? []} onClose={() => setCreating(false)} onCreated={(id) => navigate(`/usecases/${id}`)} />}
    </>
  );
}

function CreateModal({ templates, onClose, onCreated }: { templates: UseCase[]; onClose: () => void; onCreated: (id: number) => void }) {
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [template, setTemplate] = useState<string>("");
  const [nameError, setNameError] = useState<string | null>(null);
  const action = useAction();

  const create = async (e: FormEvent) => {
    e.preventDefault();
    const problem = checkName(name);
    setNameError(problem);
    if (problem) return;
    const created = await action.run(async () => {
      const config = template ? (await get<UseCase>(`/usecases/${template}`)).config! : BLANK_CONFIG;
      return post<UseCase>("/usecases", { name: name.trim(), description: description.trim(), config });
    });
    if (created) onCreated(created.id);
  };

  const submitting = useAsyncSubmit(create, action);
  return (
    <Modal title="Neuer Anwendungsfall" onClose={onClose} closeLabel="Abbrechen">
      <form className="stack" noValidate onSubmit={submitting.onSubmit}>
        <Field label="Name" error={nameError}>
          <input value={name} maxLength={120} onChange={(e) => { setName(e.target.value); setNameError(null); }} placeholder="z. B. Rechnungseingang" autoFocus />
        </Field>
        <Field label="Beschreibung" hint="Optional, erscheint in Listen und in der Übersicht.">
          <input value={description} maxLength={2000} onChange={(e) => setDescription(e.target.value)} />
        </Field>
        <Field label="Vorlage" hint="Kategorien, Felder und die Daten fürs Zielsystem passt du danach im Editor an.">
          <select value={template} onChange={(e) => setTemplate(e.target.value)}>
            <option value="">Leer (zwei Beispielkategorien)</option>
            {templates.map((u) => <option key={u.id} value={u.id}>Kopie von „{u.name}“</option>)}
          </select>
        </Field>
        <Alert>{action.error}</Alert>
        <div className="row end">
          <button type="button" className="btn ghost" onClick={onClose}>Abbrechen</button>
          <AsyncButton className="btn" type="submit" control={submitting.control} action={action} pendingLabel="Wird angelegt …" successLabel="Angelegt">Anlegen</AsyncButton>
        </div>
      </form>
    </Modal>
  );
}
