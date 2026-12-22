import { useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { formatDate, get, post, type UseCase, type UseCaseConfig } from "../api";
import { useAuth } from "../auth";
import { Alert, Empty, Loading, Modal, PageHead, useAction, useLoad } from "../components/ui";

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
  const { data } = useLoad(() => get<UseCase[]>("/usecases"), [tenant?.id]);
  const [creating, setCreating] = useState(false);
  const [name, setName] = useState("");
  const [description, setDescription] = useState("");
  const [template, setTemplate] = useState<string>("");
  const action = useAction();

  const create = async () => {
    const config = template ? (await get<UseCase>(`/usecases/${template}`)).config! : BLANK_CONFIG;
    const created = await action.run(() => post<UseCase>("/usecases", { name, description, config }));
    if (created) navigate(`/usecases/${created.id}`);
  };

  return (
    <>
      <PageHead title="Use-Cases" sub="Ein Use-Case legt fest, welche Mails erkannt werden, welche Felder ausgelesen werden und wohin das Ergebnis geht.">
        <button className="btn" onClick={() => setCreating(true)}>Neuer Use-Case</button>
      </PageHead>
      <div className="card flat">
        {!data ? <div style={{ padding: 16 }}><Loading /></div> : data.length === 0 ? <Empty>Noch keine Use-Cases.</Empty> : (
          <table>
            <thead><tr><th>Name</th><th>Kennung</th><th>Version</th><th>Status</th><th>Geändert</th><th /></tr></thead>
            <tbody>
              {data.map((u) => (
                <tr key={u.id} className="click" onClick={() => navigate(`/usecases/${u.id}`)}>
                  <td><b>{u.name}</b><div className="small muted">{u.description}</div></td>
                  <td className="mono">{u.slug}</td>
                  <td>v{u.current_version}</td>
                  <td>{u.active ? <span className="badge ok">aktiv</span> : <span className="badge">inaktiv</span>}</td>
                  <td className="small">{formatDate(u.updated_at)}</td>
                  <td style={{ textAlign: "right" }} onClick={(e) => e.stopPropagation()}>
                    <Link className="btn ghost small" to={`/playground?usecase=${u.id}`}>Testen</Link>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        )}
      </div>
      {creating && (
        <Modal title="Neuer Use-Case" onClose={() => setCreating(false)}>
          <label className="field">Name<input value={name} onChange={(e) => setName(e.target.value)} placeholder="z. B. Rechnungseingang" autoFocus /></label>
          <label className="field">Beschreibung<input value={description} onChange={(e) => setDescription(e.target.value)} /></label>
          <label className="field">
            Vorlage
            <select value={template} onChange={(e) => setTemplate(e.target.value)}>
              <option value="">Leer (zwei Beispielkategorien)</option>
              {data?.map((u) => <option key={u.id} value={u.id}>Kopie von „{u.name}“</option>)}
            </select>
            <span className="hint">Kategorien, Felder und Mapping werden danach im Editor angepasst.</span>
          </label>
          <Alert>{action.error}</Alert>
          <div className="row end"><button className="btn" disabled={name.trim().length < 2 || action.busy} onClick={() => void create()}>Anlegen</button></div>
        </Modal>
      )}
    </>
  );
}
