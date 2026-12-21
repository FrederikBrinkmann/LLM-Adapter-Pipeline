import { BrowserRouter, Navigate, Route, Routes, useParams } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import { Layout } from "./components/Layout";
import { Loading } from "./components/ui";
import ApiKeys from "./pages/ApiKeys";
import Audit from "./pages/Audit";
import CaseDetail from "./pages/CaseDetail";
import Connectors from "./pages/Connectors";
import Dashboard from "./pages/Dashboard";
import Demo from "./pages/Demo";
import Inbox from "./pages/Inbox";
import Login from "./pages/Login";
import Mailboxes from "./pages/Mailboxes";
import Playground from "./pages/Playground";
import Settings from "./pages/Settings";
import Tenants from "./pages/Tenants";
import UseCaseEditor from "./pages/UseCaseEditor";
import UseCases from "./pages/UseCases";
import Users from "./pages/Users";

/** Alte Adressen aus Mails und Doku */
function ToCase() {
  return <Navigate to={`/inbox/${useParams().id}`} replace />;
}

function Routed() {
  const { me, loading } = useAuth();
  if (loading) return <div style={{ padding: 40 }}><Loading /></div>;
  if (!me) return <Login />;
  return (
    <Routes>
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
        <Route path="users" element={<Users />} />
        <Route path="api-keys" element={<ApiKeys />} />
        <Route path="audit" element={<Audit />} />
        <Route path="settings" element={<Settings />} />
        <Route path="tenants" element={<Tenants />} />
        <Route path="*" element={<Navigate to="/" replace />} />
      </Route>
    </Routes>
  );
}

export default function App() {
  return (
    <BrowserRouter>
      <AuthProvider>
        <Routed />
      </AuthProvider>
    </BrowserRouter>
  );
}
