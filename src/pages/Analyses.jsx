import { useEffect, useState } from "react";
import { useSearchParams } from "react-router-dom";
import { Search } from "lucide-react";
import api from "../services/api.js";
import useAsync from "../hooks/useAsync.js";
import { EmptyState, ErrorState, LoadingState } from "../components/common/States.jsx";
import Pagination from "../components/common/Pagination.jsx";
import { AnalysisTable } from "./Dashboard.jsx";
import { STATUS_TEXT } from "../utils/format.js";

export default function Analyses() {
  const [params, setParams] = useSearchParams();
  const status = params.get("status") || "";
  const [q, setQ] = useState("");
  const [query, setQuery] = useState("");
  const [page, setPage] = useState(1);

  useEffect(() => {
    const t = setTimeout(() => { setQuery(q); setPage(1); }, 300);
    return () => clearTimeout(t);
  }, [q]);

  const { data, error, loading, reload } = useAsync(
    () => api.listAnalyses({ status, q: query, page, size: 20 }), [status, query, page]);

  return (
    <div className="page">
      <header className="page-head"><h1>Analyses</h1></header>
      <div className="toolbar">
        <div className="search">
          <Search size={16} aria-hidden="true" />
          <input aria-label="Search analyses by patient" placeholder="Search by patient name or ID" value={q}
            onChange={(e) => setQ(e.target.value)} />
        </div>
        <select aria-label="Filter by status" value={status}
          onChange={(e) => { setPage(1); setParams(e.target.value ? { status: e.target.value } : {}); }}>
          <option value="">All statuses</option>
          {Object.entries(STATUS_TEXT).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
        </select>
      </div>
      <section className="card">
        {loading && <LoadingState />}
        {error && <ErrorState error={error} onRetry={reload} />}
        {data?.items.length === 0 && <EmptyState title="No analyses match these filters" />}
        {data?.items.length > 0 && (
          <>
            <AnalysisTable rows={data.items} />
            <Pagination page={data.page} size={data.size} total={data.total} onPage={setPage} />
          </>
        )}
      </section>
    </div>
  );
}
