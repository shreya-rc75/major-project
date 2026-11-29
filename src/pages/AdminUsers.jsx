import { useState } from "react";
import { UserPlus } from "lucide-react";
import api from "../services/api.js";
import useAsync from "../hooks/useAsync.js";
import { useAuth } from "../context/AuthContext.jsx";
import { ErrorState, InlineError, LoadingState } from "../components/common/States.jsx";
import Modal from "../components/common/Modal.jsx";
import Pagination from "../components/common/Pagination.jsx";
import { fmtDate } from "../utils/format.js";

const ROLES = ["admin", "clinician", "technician", "viewer"];

export default function AdminUsers() {
  const { user: me } = useAuth();
  const [page, setPage] = useState(1);
  const [creating, setCreating] = useState(false);
  const [error, setError] = useState(null);
  const { data, error: loadError, loading, reload } = useAsync(() => api.listUsers({ page, size: 20 }), [page]);

  const update = async (u, changes) => {
    setError(null);
    try {
      await api.updateUser(u.id, changes);
      reload();
    } catch (err) {
      setError(err);
    }
  };

  return (
    <div className="page">
      <header className="page-head">
        <h1>Users</h1>
        <button type="button" className="btn primary" onClick={() => setCreating(true)}><UserPlus size={18} aria-hidden="true" /> Add user</button>
      </header>
      <InlineError error={error} />
      <section className="card">
        {loading && <LoadingState />}
        {loadError && <ErrorState error={loadError} onRetry={reload} />}
        {data && (
          <>
            <div className="table-wrap">
              <table>
                <thead><tr><th>Name</th><th>Email</th><th>Role</th><th>2FA</th><th>Last login</th><th>Active</th></tr></thead>
                <tbody>
                  {data.items.map((u) => (
                    <tr key={u.id}>
                      <td>{u.full_name}{u.id === me.id && <span className="muted small"> (you)</span>}</td>
                      <td>{u.email}</td>
                      <td>
                        <select aria-label={`Role for ${u.full_name}`} value={u.role} disabled={u.id === me.id}
                          onChange={(e) => update(u, { role: e.target.value })}>
                          {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                        </select>
                      </td>
                      <td>{u.totp_enabled ? "On" : "Off"}</td>
                      <td>{fmtDate(u.last_login_at, true)}</td>
                      <td>
                        <input type="checkbox" aria-label={`${u.full_name} active`} checked={u.is_active} disabled={u.id === me.id}
                          onChange={(e) => update(u, { is_active: e.target.checked })} />
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} size={data.size} total={data.total} onPage={setPage} />
          </>
        )}
      </section>
      {creating && <CreateUser onClose={() => setCreating(false)} onCreated={() => { setCreating(false); reload(); }} />}
    </div>
  );
}

function CreateUser({ onClose, onCreated }) {
  const [f, setF] = useState({ full_name: "", email: "", password: "", role: "technician" });
  const [error, setError] = useState(null);
  const set = (k) => (e) => setF((s) => ({ ...s, [k]: e.target.value }));
  const submit = async (e) => {
    e.preventDefault();
    setError(null);
    try {
      await api.createUser(f);
      onCreated();
    } catch (err) {
      setError(err);
    }
  };
  return (
    <Modal title="Add user" onClose={onClose}>
      <form onSubmit={submit}>
        <label htmlFor="u-name">Full name</label>
        <input id="u-name" value={f.full_name} onChange={set("full_name")} />
        <label htmlFor="u-email">Email</label>
        <input id="u-email" type="email" value={f.email} onChange={set("email")} />
        <label htmlFor="u-pw">Temporary password</label>
        <input id="u-pw" type="password" autoComplete="new-password" value={f.password} onChange={set("password")} />
        <p className="hint">At least 8 characters with letters and digits. Ask the user to change it after first sign-in.</p>
        <label htmlFor="u-role">Role</label>
        <select id="u-role" value={f.role} onChange={set("role")}>{ROLES.map((r) => <option key={r} value={r}>{r}</option>)}</select>
        <InlineError error={error} />
        <div className="actions">
          <button type="button" className="btn ghost" onClick={onClose}>Cancel</button>
          <button className="btn primary" disabled={!f.full_name || !f.email || !f.password}>Create user</button>
        </div>
      </form>
    </Modal>
  );
}
