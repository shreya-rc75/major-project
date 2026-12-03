import { useState } from "react";
import { Link, useParams } from "react-router-dom";
import { ArrowLeft, Pencil, PlusCircle } from "lucide-react";
import api from "../services/api.js";
import useAsync from "../hooks/useAsync.js";
import { can, useAuth } from "../context/AuthContext.jsx";
import { EmptyState, ErrorState, LoadingState } from "../components/common/States.jsx";
import Modal from "../components/common/Modal.jsx";
import PatientForm from "../components/PatientForm.jsx";
import RiskPanel from "../components/risk/RiskPanel.jsx";
import { AnalysisTable } from "./Dashboard.jsx";
import { age, fmtDate } from "../utils/format.js";

export default function PatientDetail() {
  const { id } = useParams();
  const { user } = useAuth();
  const [editing, setEditing] = useState(false);
  const { data: p, error, loading, reload } = useAsync(() => api.getPatient(id), [id]);

  if (loading) return <div className="page"><LoadingState /></div>;
  if (error) return <div className="page"><ErrorState error={error} onRetry={reload} /></div>;

  return (
    <div className="page">
      <Link to="/patients" className="back"><ArrowLeft size={16} aria-hidden="true" /> Patient records</Link>
      <header className="page-head">
        <div>
          <p className="eyebrow">{p.patient_code}</p>
          <h1>{p.full_name}</h1>
        </div>
        {can(user, "writePatients") && (
          <div className="actions">
            <button type="button" className="btn secondary" onClick={() => setEditing(true)}>
              <Pencil size={16} aria-hidden="true" /> Edit
            </button>
            <Link to={`/analyses/new?patient=${p.id}`} className="btn primary">
              <PlusCircle size={16} aria-hidden="true" /> New analysis
            </Link>
          </div>
        )}
      </header>

      <section className="two-col">
        <div className="card">
          <h2>Details</h2>
          <dl className="details">
            <dt>Date of birth</dt><dd>{fmtDate(p.date_of_birth)}{p.date_of_birth && ` (${age(p.date_of_birth)} y)`}</dd>
            <dt>HPV status</dt><dd>{p.hpv_status || "—"}</dd>
            <dt>Phone</dt><dd>{p.phone || "—"}</dd>
            <dt>Email</dt><dd>{p.email || "—"}</dd>
            <dt>Address</dt><dd>{p.address || "—"}</dd>
            <dt>Clinical notes</dt><dd className="pre">{p.clinical_notes || "—"}</dd>
            <dt>Registered</dt><dd>{fmtDate(p.created_at, true)}</dd>
          </dl>
        </div>
        <div className="card">
          <h2>Specimens</h2>
          {p.specimens.length === 0 ? <EmptyState title="No specimens recorded" /> : (
            <ul className="plain-list">
              {p.specimens.map((s) => (
                <li key={s.id}>
                  <strong>{s.specimen_type.replace("_", " ")}</strong> · collected {fmtDate(s.collection_date)}
                  {s.collected_by && <> by {s.collected_by}</>}
                  {s.notes && <div className="muted small">{s.notes}</div>}
                </li>
              ))}
            </ul>
          )}
        </div>
      </section>

      <RiskPanel patient={p} />

      <section className="card">
        <h2>Analysis history</h2>
        {p.analyses.length === 0 ? <EmptyState title="No analyses for this patient yet" /> : <AnalysisTable rows={p.analyses} />}
      </section>

      {editing && (
        <Modal title="Edit patient" onClose={() => setEditing(false)} wide>
          <PatientForm initial={p} onCancel={() => setEditing(false)}
            onSubmit={async (values) => {
              await api.updatePatient(p.id, values);
              setEditing(false);
              reload();
            }} />
        </Modal>
      )}
    </div>
  );
}
