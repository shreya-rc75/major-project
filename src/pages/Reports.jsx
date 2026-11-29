import { useEffect, useState } from "react";
import { Link } from "react-router-dom";
import { Download, Printer, Search } from "lucide-react";
import api from "../services/api.js";
import useAsync from "../hooks/useAsync.js";
import { EmptyState, ErrorState, InlineError, LoadingState } from "../components/common/States.jsx";
import { LabelBadge } from "../components/common/Badges.jsx";
import Pagination from "../components/common/Pagination.jsx";
import { fmtDate } from "../utils/format.js";

export default function Reports() {
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);
  const [actionError, setActionError] = useState(null);
  useEffect(() => {
    const t = setTimeout(() => { setQuery(q); setPage(1); }, 300);
    return () => clearTimeout(t);
  }, [q]);
  const { data, error, loading, reload } = useAsync(() => api.listReports({ q: query, page, size: 20 }), [query, page]);

  const download = (r) => api.downloadReport(r).catch(setActionError);
  const print = async (r) => {
    try {
      const url = URL.createObjectURL(await api.fileBlob(`/reports/${r.id}/download`));
      const w = window.open(url);
      w?.addEventListener("load", () => w.print());
    } catch (err) {
      setActionError(err);
    }
  };

  return (
    <div className="page">
      <header className="page-head">
        <h1>Reports</h1>
        <p className="muted">Generate a report from any completed analysis page.</p>
      </header>
      <div className="toolbar">
        <div className="search">
          <Search size={16} aria-hidden="true" />
          <input aria-label="Search reports" placeholder="Search by patient or report ID" value={q} onChange={(e) => setQ(e.target.value)} />
        </div>
      </div>
      <InlineError error={actionError} />
      <section className="card">
        {loading && <LoadingState />}
        {error && <ErrorState error={error} onRetry={reload} />}
        {data?.items.length === 0 && <EmptyState title="No reports yet">Open a completed analysis and click “Generate PDF report”.</EmptyState>}
        {data?.items.length > 0 && (
          <>
            <div className="table-wrap">
              <table>
                <thead><tr><th>Report</th><th>Patient</th><th>AI finding</th><th>Status</th><th>Generated</th><th><span className="sr-only">Actions</span></th></tr></thead>
                <tbody>
                  {data.items.map((r) => (
                    <tr key={r.id}>
                      <td className="mono">{r.report_code}<div><Link to={`/analyses/${r.analysis_id}`} className="small">Analysis #{r.analysis_id}</Link></div></td>
                      <td>{r.patient_name}<div className="muted small">{r.patient_code}</div></td>
                      <td><LabelBadge label={r.overall_label} /></td>
                      <td><span className={`badge ${r.status.includes("PRELIMINARY") ? "warn" : "ok"}`}>{r.status.toLowerCase()}</span></td>
                      <td>{fmtDate(r.created_at, true)}</td>
                      <td className="row-actions">
                        <button type="button" className="icon-btn" onClick={() => download(r)} aria-label={`Download ${r.report_code}`} title="Download PDF"><Download size={17} /></button>
                        <button type="button" className="icon-btn" onClick={() => print(r)} aria-label={`Print ${r.report_code}`} title="Print"><Printer size={17} /></button>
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
    </div>
  );
}
