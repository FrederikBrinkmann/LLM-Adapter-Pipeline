import { BrowserRouter, Navigate, Route, Routes, useParams } from "react-router-dom";
import { APP_BASE } from "./api";
import { AuthProvider, useAuth } from "./auth";
import { Layout } from "./components/Layout";
import { ConfirmProvider, Loading, ToastProvider } from "./components/ui";
import Account from "./pages/Account";
import ApiKeys from "./pages/ApiKeys";
import Audit from "./pages/Audit";
import CaseDetail from "./pages/CaseDetail";
import Connectors from "./pages/Connectors";
import Dashboard from "./pages/Dashboard";
import Demo from "./pages/Demo";
import Inbox from "./pages/Inbox";
import InviteAccept from "./pages/InviteAccept";
import Login from "./pages/Login";
import Mailboxes from "./pages/Mailboxes";
import Members from "./pages/Members";
import Playground from "./pages/Playground";
import Settings from "./pages/Settings";
import Tenants from "./pages/Tenants";
import Terms from "./pages/Terms";
import UseCaseEditor from "./pages/UseCaseEditor";
import UseCases from "./pages/UseCases";

/** Alte Adressen aus Mails und Doku */
function ToCase() {
  return <Navigate to={`/inbox/${useParams().id}`} replace />;
}

function Routed() {
  const { me, loading } = useAuth();
  if (loading) return <div style={{ padding: 40 }}><Loading /></div>;
  // Nicht angemeldet: jede Adresse zeigt die Anmeldung und führt danach dorthin zurück
  if (!me) return <Login />;
  // Nutzungsbedingungen noch nicht akzeptiert: nur Zustimmung oder Konto löschen
  if (me.terms.required) {
    return (
      <Routes>
        <Route path="konto" element={<Account standalone />} />
        <Route path="*" element={<Terms />} />
      </Routes>
    );
  }
  return (
    <Routes>
      <Route path="login" element={<Navigate to="/" replace />} />
      <Route path="einladung" element={<InviteAccept />} />
      {/* Alte Links mit dem Token im Pfad gelten nicht mehr */}
      <Route path="einladung/*" element={<InviteAccept legacy />} />
      <Route path="demo" element={<Demo />} />
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="inbox" element={<Inbox />} />
        <Route path="inbox/:id" element={<CaseDetail />} />
        <Route path="review" element={<Navigate to="/inbox" replace />} />
        <Route path="review/:id" element={<ToCase />} />
        <Route path="jobs" element={<Navigate to="/inbox?view=all" replace />} />
        <Route path="jobs/:id" element={<ToCase />} />
        <Route path="playground" element={<Playground />} />
        <Route path="usecases" element={<UseCases />} />
        <Route path="usecases/:id" element={<UseCaseEditor />} />
        <Route path="connectors" element={<Connectors />} />
        <Route path="mailboxes" element={<Mailboxes />} />
        <Route path="members" element={<Members />} />
        <Route path="users" element={<Navigate to="/members" replace />} />
        <Route path="api-keys" element={<ApiKeys />} />
        <Route path="audit" element={<Audit />} />
        <Route path="settings" element={<Settings />} />
        <Route path="tenants" element={<Tenants />} />
        <Route path="konto" element={<Account />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter basename={APP_BASE.replace(/\/$/, "") || "/"}>
      <AuthProvider>
        <ToastProvider>
          <ConfirmProvider>
            <Routed />
          </ConfirmProvider>
        </ToastProvider>
      </AuthProvider>
    </BrowserRouter>
  );
}
