import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider, useAuth } from "./auth";
import { Layout } from "./components/Layout";
import { Loading } from "./components/ui";
import ApiKeys from "./pages/ApiKeys";
import Audit from "./pages/Audit";
import Connectors from "./pages/Connectors";
import Dashboard from "./pages/Dashboard";
import JobDetail from "./pages/JobDetail";
import Jobs from "./pages/Jobs";
import Login from "./pages/Login";
import Mailboxes from "./pages/Mailboxes";
import Playground from "./pages/Playground";
import Review from "./pages/Review";
import ReviewDetail from "./pages/ReviewDetail";
import Settings from "./pages/Settings";
import Tenants from "./pages/Tenants";
import UseCaseEditor from "./pages/UseCaseEditor";
import UseCases from "./pages/UseCases";
import Users from "./pages/Users";

function Routed() {
  const { me, loading } = useAuth();
  if (loading) return <div style={{ padding: 40 }}><Loading /></div>;
  if (!me) return <Login />;
  return (
    <Routes>
      <Route element={<Layout />}>
        <Route index element={<Dashboard />} />
        <Route path="inbox" element={<Review />} />
        <Route path="demo" element={<Navigate to="/playground" replace />} />
        <Route path="review" element={<Review />} />
        <Route path="review/:id" element={<ReviewDetail />} />
        <Route path="jobs" element={<Jobs />} />
        <Route path="jobs/:id" element={<JobDetail />} />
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
