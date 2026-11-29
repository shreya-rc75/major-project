import { Navigate, Outlet, useLocation } from "react-router-dom";
import { can, useAuth } from "../../context/AuthContext.jsx";
import { LoadingState } from "../common/States.jsx";

export default function ProtectedRoute({ perm, children }) {
  const { user, loading } = useAuth();
  const location = useLocation();
  if (loading) return <LoadingState label="Checking session…" />;
  if (!user) return <Navigate to="/login" replace state={{ from: location.pathname }} />;
  if (perm && !can(user, perm)) {
    return (
      <div className="page">
        <h1>Access denied</h1>
        <p className="muted">Your role ({user.role}) does not have permission to view this page.</p>
      </div>
    );
  }
  return children || <Outlet />;
}
