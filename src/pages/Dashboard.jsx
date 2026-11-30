import { Link } from "react-router-dom";
import { Activity, AlertCircle, ClipboardCheck, PlusCircle, Users } from "lucide-react";
import api from "../services/api.js";
import useAsync from "../hooks/useAsync.js";
import { can, useAuth } from "../context/AuthContext.jsx";
import { EmptyState, ErrorState, LoadingState } from "../components/common/States.jsx";
import { LabelBadge, StatusBadge } from "../components/common/Badges.jsx";
import { LABELS, LABEL_COLORS, RISK_COLORS, RISK_TEXT, STAGES, STAGE_COLORS, STAGE_SHORT, STATUS_TEXT, fmtDate, pct } from "../utils/format.js";

export default function Dashboard() {
  const { user } = useAuth();
  const { data, error, loading, reload } = useAsync(() => api.stats(), []);

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <p className="eyebrow">Welcome, {user.full_name}</p>
          <h1>Screening dashboard</h1>
        </div>
        {can(user, "writePatients") && (
          <Link to="/analyses/new" className="btn primary">
            <PlusCircle size={18} aria-hidden="true" /> New analysis
          </Link>
        )}
      </header>

      {loading && <LoadingState />}
      {error && <ErrorState error={error} onRetry={reload} />}
      {data && (
        <>
          <section className="stat-grid">
            <Stat icon={Users} label="Patients" value={data.total_patients} to="/patients" />
            <Stat icon={Activity} label="Analyses" value={data.total_analyses} to="/analyses" />
            <Stat icon={AlertCircle} label="Awaiting clinician review" value={data.awaiting_review}
              to="/analyses?status=completed" highlight={data.awaiting_review > 0} />
            <Stat icon={ClipboardCheck} label="Reviewed" value={data.analyses_by_status.reviewed || 0}
              to="/analyses?status=reviewed" />
          </section>

          <section className="two-col">
            <div className="card">
              <h2>Analyses by status</h2>
              <ul className="bar-list">
                {Object.entries(data.analyses_by_status).map(([status, n]) => (
                  <li key={status}>
                    <span>{STATUS_TEXT[status]}</span>
                    <div className="bar" aria-hidden="true">
                      <div style={{ width: `${data.total_analyses ? (n / data.total_analyses) * 100 : 0}%` }} />
                    </div>
                    <strong>{n}</strong>
                  </li>
                ))}
              </ul>
            </div>
            <div className="card">
              <h2>AI findings</h2>
              {Object.keys(data.findings_by_label).length === 0 ? (
                <EmptyState title="No completed analyses yet" />
              ) : (
                <ul className="bar-list">
                  {Object.entries(data.findings_by_label).map(([label, n]) => {
                    const total = Object.values(data.findings_by_label).reduce((a, b) => a + b, 0);
                    return (
                      <li key={label}>
                        <span>{LABELS[label]}</span>
                        <div className="bar" aria-hidden="true">
                          <div style={{ width: `${(n / total) * 100}%`, background: LABEL_COLORS[label] }} />
                        </div>
                        <strong>{n}</strong>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </section>

          <section className="two-col">
            <div className="card">
              <h2>Lesion stages found (Bethesda)</h2>
              {Object.keys(data.findings_by_stage || {}).length === 0 ? (
                <EmptyState title="No staged analyses yet">Stages appear once the RIVA stage model is installed.</EmptyState>
              ) : (
                <ul className="bar-list">
                  {STAGES.map((s) => {
                    const n = data.findings_by_stage[s] || 0;
                    const total = Object.values(data.findings_by_stage).reduce((a, b) => a + b, 0);
                    return (
                      <li key={s}>
                        <span>{STAGE_SHORT[s]}</span>
                        <div className="bar" aria-hidden="true"><div style={{ width: `${(n / total) * 100}%`, background: STAGE_COLORS[s] }} /></div>
                        <strong>{n}</strong>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
            <div className="card">
              <h2>Patient risk (latest assessment)</h2>
              {Object.values(data.risk_by_category || {}).every((n) => !n) ? (
                <EmptyState title="No risk assessments yet">Open a patient and use “New risk assessment”.</EmptyState>
              ) : (
                <ul className="bar-list">
                  {["low", "moderate", "high"].map((k) => {
                    const n = data.risk_by_category[k] || 0;
                    const total = Object.values(data.risk_by_category).reduce((a, b) => a + b, 0);
                    return (
                      <li key={k}>
                        <span>{RISK_TEXT[k]} risk</span>
                        <div className="bar" aria-hidden="true"><div style={{ width: `${(n / total) * 100}%`, background: RISK_COLORS[k] }} /></div>
                        <strong>{n}</strong>
                      </li>
                    );
                  })}
                </ul>
              )}
            </div>
          </section>

          <section className="card">
            <div className="card-head">
              <h2>Recent analyses</h2>
              <Link to="/analyses">View all</Link>
            </div>
            {data.recent_analyses.length === 0 ? (
              <EmptyState title="No analyses yet">Start by creating a new analysis for a patient.</EmptyState>
            ) : (
              <AnalysisTable rows={data.recent_analyses} />
            )}
          </section>
        </>
      )}
    </div>
  );
}

function Stat({ icon: Icon, label, value, to, highlight }) {
  return (
    <Link to={to} className={`stat ${highlight ? "highlight" : ""}`}>
      <Icon size={22} aria-hidden="true" />
      <span className="value">{value}</span>
      <span className="label">{label}</span>
    </Link>
  );
}

export function AnalysisTable({ rows }) {
  return (
    <div className="table-wrap">
      <table>
        <thead>
          <tr>
            <th>ID</th><th>Patient</th><th>Status</th><th>AI finding</th><th>Confidence</th><th>Created</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((a) => (
            <tr key={a.id}>
              <td><Link to={`/analyses/${a.id}`}>#{a.id}</Link></td>
              <td>{a.patient_name}<div className="muted small">{a.patient_code}</div></td>
              <td><StatusBadge status={a.status} /></td>
              <td><LabelBadge label={a.overall_label} /></td>
              <td>{pct(a.overall_confidence)}</td>
              <td>{fmtDate(a.created_at, true)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}
