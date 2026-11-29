import { useEffect, useState } from "react";
import { Link, useNavigate } from "react-router-dom";
import { Search, UserPlus } from "lucide-react";
import api from "../services/api.js";
import useAsync from "../hooks/useAsync.js";
import { can, useAuth } from "../context/AuthContext.jsx";
import { EmptyState, ErrorState, LoadingState } from "../components/common/States.jsx";
import Pagination from "../components/common/Pagination.jsx";
import Modal from "../components/common/Modal.jsx";
import PatientForm from "../components/PatientForm.jsx";
import { age, fmtDate } from "../utils/format.js";

export default function PatientRecords() {
  const { user } = useAuth();
  const navigate = useNavigate();
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [sort, setSort] = useState("created_at:desc");
  const [creating, setCreating] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => { setQuery(q); setPage(1); }, 300); // debounce search
    return () => clearTimeout(t);
  }, [q]);

  const [sortField, order] = sort.split(":");
  const { data, error, loading, reload } = useAsync(
    () => api.listPatients({ q: query, page, size: 15, sort: sortField, order }), [query, page, sortField, order]);

  return (
    <div className="page">
      <header className="page-head">
        <h1>Patient records</h1>
        {can(user, "writePatients") && (
          <button type="button" className="btn primary" onClick={() => setCreating(true)}>
            <UserPlus size={18} aria-hidden="true" /> Register patient
          </button>
        )}
      </header>
      <div className="toolbar">
        <div className="search">
          <Search size={16} aria-hidden="true" />
          <input aria-label="Search patients" placeholder="Search by name, patient ID or phone"
            value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
        <select aria-label="Sort patients" value={sort} onChange={(e) => setSort(e.target.value)}>
          <option value="created_at:desc">Newest first</option>
          <option value="created_at:asc">Oldest first</option>
          <option value="full_name:asc">Name A–Z</option>
          <option value="full_name:desc">Name Z–A</option>
          <option value="patient_code:asc">Patient ID</option>
        </select>
      </div>
      <section className="card">
        {loading && <LoadingState />}
        {error && <ErrorState error={error} onRetry={reload} />}
        {data && data.items.length === 0 && (
          <EmptyState title={query ? "No matching patients" : "No patients yet"}>
            {query ? "Try a different search." : "Register the first patient to begin."}
          </EmptyState>
        )}
        {data && data.items.length > 0 && (
          <>
            <div className="table-wrap">
              <table>
                <thead>
                  <tr><th>Patient ID</th><th>Name</th><th>Age</th><th>HPV</th><th>Phone</th><th>Registered</th></tr>
                </thead>
                <tbody>
                  {data.items.map((p) => (
                    <tr key={p.id} className="clickable" onClick={() => navigate(`/patients/${p.id}`)}>
                      <td><Link to={`/patients/${p.id}`} onClick={(e) => e.stopPropagation()}>{p.patient_code}</Link></td>
                      <td>{p.full_name}</td>
                      <td>{age(p.date_of_birth) ?? "—"}</td>
                      <td>{p.hpv_status || "—"}</td>
                      <td>{p.phone || "—"}</td>
                      <td>{fmtDate(p.created_at)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
            <Pagination page={data.page} size={data.size} total={data.total} onPage={setPage} />
          </>
        )}
      </section>
      {creating && (
        <Modal title="Register patient" onClose={() => setCreating(false)} wide>
          <PatientForm onCancel={() => setCreating(false)} submitLabel="Register patient"
            onSubmit={async (values) => {
              const p = await api.createPatient(values);
              navigate(`/patients/${p.id}`);
            }} />
        </Modal>
      )}
    </div>
  );
}
