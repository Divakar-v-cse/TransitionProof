import { Navigate, Route, Routes, useLocation } from "react-router-dom";
import type { ReactNode } from "react";
import Layout from "./components/Layout";
import { Spinner, ToastProvider } from "./components/ui";
import { useAuth } from "./lib/auth";
import Login from "./pages/Login";
import Register from "./pages/Register";
import Dashboard from "./pages/Dashboard";
import Projects from "./pages/Projects";
import ProjectForm from "./pages/ProjectForm";
import ProjectDetail from "./pages/ProjectDetail";
import Evidence from "./pages/Evidence";
import Verifications from "./pages/Verifications";
import Configurations from "./pages/Configurations";
import Drifts from "./pages/Drifts";
import Risks from "./pages/Risks";
import Remediation from "./pages/Remediation";
import Readiness from "./pages/Readiness";
import Audit from "./pages/Audit";
import Reports from "./pages/Reports";
import Infrastructure from "./pages/Infrastructure";
import MigrationRisk from "./pages/MigrationRisk";
import Cutover from "./pages/Cutover";
import Backups from "./pages/Backups";
import Monitoring from "./pages/Monitoring";
import Incidents from "./pages/Incidents";
import Profile from "./pages/Profile";
import Users from "./pages/Users";
import NotFound from "./pages/NotFound";

function Protected({ children, adminOnly = false }: { children: ReactNode; adminOnly?: boolean }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <div className="p-8"><Spinner label="Checking your session..." /></div>;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  if (adminOnly && user.role !== "admin") return <Navigate to="/" replace />;
  return <Layout>{children}</Layout>;
}

export default function App() {
  const { user, loading } = useAuth();
  return (
    <ToastProvider>
      <Routes>
        <Route path="/login" element={loading ? <div className="p-8"><Spinner /></div> : user ? <Navigate to="/" replace /> : <Login />} />
        <Route path="/register" element={loading ? <div className="p-8"><Spinner /></div> : user ? <Navigate to="/" replace /> : <Register />} />

        <Route path="/" element={<Protected><Dashboard /></Protected>} />
        <Route path="/projects" element={<Protected><Projects /></Protected>} />
        <Route path="/projects/new" element={<Protected><ProjectForm /></Protected>} />
        <Route path="/projects/:id" element={<Protected><ProjectDetail /></Protected>} />
        <Route path="/projects/:id/edit" element={<Protected><ProjectForm /></Protected>} />
        <Route path="/projects/:id/evidence" element={<Protected><Evidence /></Protected>} />
        <Route path="/projects/:id/verifications" element={<Protected><Verifications /></Protected>} />
        <Route path="/projects/:id/configurations" element={<Protected><Configurations /></Protected>} />
        <Route path="/projects/:id/drifts" element={<Protected><Drifts /></Protected>} />
        <Route path="/projects/:id/risks" element={<Protected><Risks /></Protected>} />
        <Route path="/projects/:id/remediation" element={<Protected><Remediation /></Protected>} />
        <Route path="/projects/:id/readiness" element={<Protected><Readiness /></Protected>} />
        <Route path="/projects/:id/infrastructure" element={<Protected><Infrastructure /></Protected>} />
        <Route path="/projects/:id/migration-risk" element={<Protected><MigrationRisk /></Protected>} />
        <Route path="/projects/:id/cutover" element={<Protected><Cutover /></Protected>} />
        <Route path="/projects/:id/backups" element={<Protected><Backups /></Protected>} />
        <Route path="/projects/:id/monitoring" element={<Protected><Monitoring /></Protected>} />
        <Route path="/projects/:id/incidents" element={<Protected><Incidents /></Protected>} />
        <Route path="/projects/:id/audit" element={<Protected><Audit /></Protected>} />
        <Route path="/projects/:id/reports" element={<Protected><Reports /></Protected>} />
        <Route path="/profile" element={<Protected><Profile /></Protected>} />
        <Route path="/admin/users" element={<Protected adminOnly><Users /></Protected>} />

        <Route path="*" element={<NotFound />} />
      </Routes>
    </ToastProvider>
  );
}
