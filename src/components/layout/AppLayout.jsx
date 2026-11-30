import { NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  Activity,
  FileText,
  LayoutDashboard,
  LogOut,
  Microscope,
  PlusCircle,
  ShieldCheck,
  Users,
  UserCog,
} from "lucide-react";
import { can, useAuth } from "../../context/AuthContext.jsx";
import DisclaimerBanner from "../common/DisclaimerBanner.jsx";

const NAV = [
  { to: "/dashboard", label: "Dashboard", icon: LayoutDashboard },
  { to: "/analyses/new", label: "New analysis", icon: PlusCircle, perm: "writePatients" },
  { to: "/analyses", label: "Analyses", icon: Activity, end: true },
  { to: "/patients", label: "Patient records", icon: Users },
  { to: "/reports", label: "Reports", icon: FileText },
  { to: "/admin/users", label: "Users", icon: UserCog, perm: "admin" },
  { to: "/security", label: "Security", icon: ShieldCheck },
];

export default function AppLayout() {
  const { user, logout } = useAuth();
  const navigate = useNavigate();
  return (
    <div className="shell">
      <a className="skip-link" href="#main">
        Skip to content
      </a>
      <aside className="sidebar">
        <div className="brand">
          <Microscope size={24} aria-hidden="true" />
          <span>NextCervical</span>
        </div>
        <nav aria-label="Main">
          {NAV.filter((n) => !n.perm || can(user, n.perm)).map(({ to, label, icon: Icon, end }) => (
            <NavLink key={to} to={to} end={end} className={({ isActive }) => (isActive ? "active" : "")}>
              <Icon size={18} aria-hidden="true" />
              {label}
            </NavLink>
          ))}
        </nav>
        <div className="sidebar-user">
          <div>
            <strong>{user.full_name}</strong>
            <span className="role">{user.role}</span>
          </div>
          <button
            type="button"
            className="icon-btn"
            aria-label="Log out"
            title="Log out"
            onClick={async () => {
              await logout();
              navigate("/login");
            }}
          >
            <LogOut size={18} />
          </button>
        </div>
      </aside>
      <div className="content">
        <DisclaimerBanner compact />
        <main id="main" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
    </div>
  );
}
