import { Navigate, Route, Routes } from "react-router-dom";
import { AuthProvider } from "./context/AuthContext.jsx";
import ProtectedRoute from "./components/layout/ProtectedRoute.jsx";
import AppLayout from "./components/layout/AppLayout.jsx";
import Login from "./pages/Login.jsx";
import { ForgotPassword, ResetPassword } from "./pages/PasswordReset.jsx";
import Dashboard from "./pages/Dashboard.jsx";
import PatientRecords from "./pages/PatientRecords.jsx";
import PatientDetail from "./pages/PatientDetail.jsx";
import NewAnalysis from "./pages/NewAnalysis.jsx";
import Analyses from "./pages/Analyses.jsx";
import DiagnosisResults from "./pages/DiagnosisResults.jsx";
import Reports from "./pages/Reports.jsx";
import Security from "./pages/Security.jsx";
import AdminUsers from "./pages/AdminUsers.jsx";

export function AppRoutes() {
  return (
    <Routes>
      <Route path="/login" element={<Login />} />
      <Route path="/forgot-password" element={<ForgotPassword />} />
      <Route path="/reset-password" element={<ResetPassword />} />
      <Route element={<ProtectedRoute><AppLayout /></ProtectedRoute>}>
        <Route path="/dashboard" element={<Dashboard />} />
        <Route path="/patients" element={<PatientRecords />} />
        <Route path="/patients/:id" element={<PatientDetail />} />
        <Route path="/analyses" element={<Analyses />} />
        <Route path="/analyses/new" element={<ProtectedRoute perm="writePatients"><NewAnalysis /></ProtectedRoute>} />
        <Route path="/analyses/:id" element={<DiagnosisResults />} />
        <Route path="/reports" element={<Reports />} />
        <Route path="/security" element={<Security />} />
        <Route path="/admin/users" element={<ProtectedRoute perm="admin"><AdminUsers /></ProtectedRoute>} />
      </Route>
      <Route path="/" element={<Navigate to="/dashboard" replace />} />
      <Route path="*" element={<div className="page"><h1>Page not found</h1><a href="/dashboard">Go to dashboard</a></div>} />
    </Routes>
  );
}

export default function App() {
  return (
    <AuthProvider>
      <AppRoutes />
    </AuthProvider>
  );
}
