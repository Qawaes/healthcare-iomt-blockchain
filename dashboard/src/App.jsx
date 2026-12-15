import { useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { clearSession, isSessionActive, routeAccess } from "./auth/session.js";
import { useAuthSession } from "./auth/useAuthSession.js";
import { Sidebar } from "./components/Sidebar";
import { Topbar } from "./components/Topbar";
import Blockchain from "./pages/Blockchain";
import Dashboard from "./pages/Dashboard";
import Devices from "./pages/Devices";
import HealthcareWorkers from "./pages/HealthcareWorkers";
import PatientDetails from "./pages/PatientDetails";
import Patients from "./pages/Patients";
import SecurityEvents from "./pages/SecurityEvents";
import Sensors from "./pages/Sensors";
import IDS from "./pages/IDS";
import Settings from "./pages/Settings";
import SystemLogs from "./pages/SystemLogs";
import Login from "./pages/Login";

function AppShell() {
  const [collapsed, setCollapsed] = useState(false);
  const [mobileOpen, setMobileOpen] = useState(false);

  const closeMobileSidebar = () => setMobileOpen(false);

  return (
    <div className="min-h-screen bg-abyss text-slate-200">
      <Sidebar
        collapsed={collapsed}
        onToggleCollapse={() => setCollapsed((value) => !value)}
        mobileOpen={mobileOpen}
        onNavigate={closeMobileSidebar}
        onLogout={clearSession}
      />
      {mobileOpen && (
        <button
          type="button"
          aria-label="Close navigation"
          onClick={closeMobileSidebar}
          className="fixed inset-0 z-30 bg-black/60 lg:hidden"
        />
      )}
      <div className="min-h-screen lg:pl-64" data-sidebar-collapsed={collapsed}>
        <Topbar onOpenSidebar={() => setMobileOpen(true)} />
        <main className="mx-auto max-w-[1800px] p-4 sm:p-6">
          <Routes>
            <Route path="/" element={<Dashboard />} />
            <Route path="/patients" element={<Patients />} />
            <Route path="/patients/:patientId" element={<PatientDetails />} />
            <Route path="/healthcare-workers" element={<HealthcareWorkers />} />
            <Route path="/devices" element={<Devices />} />
            <Route path="/sensors" element={<Sensors />} />
            <Route path="/security-events" element={<SecurityEvents />} />
            <Route path="/blockchain" element={<Blockchain />} />
            <Route path="/system-logs" element={<SystemLogs />} />
            <Route path="/settings" element={<Settings />} />
            <Route path="/ids" element={<IDS />} />
            <Route path="*" element={<Navigate to="/" replace />} />
          </Routes>
        </main>
      </div>
    </div>
  );
}

function RequireAuth() {
  const session = useAuthSession();
  const access = routeAccess(session);
  if (access === "login") return <Navigate to="/login" replace />;
  return <AppShell key={session.expiresAt} />;
}

function LoginRoute() {
  const session = useAuthSession();
  if (isSessionActive(session)) {
    return <Navigate to="/" replace />;
  }
  return <Login />;
}

function App() {
  return (
    <BrowserRouter>
      <Routes>
        <Route path="/login" element={<LoginRoute />} />
        <Route path="*" element={<RequireAuth />} />
      </Routes>
    </BrowserRouter>
  );
}

export default App