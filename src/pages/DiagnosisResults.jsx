import { useCallback, useEffect, useRef, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { AlertTriangle, ArrowLeft, FileDown, Loader2, Play, Trash2 } from "lucide-react";
import api from "../services/api.js";
import { can, useAuth } from "../context/AuthContext.jsx";
import { EmptyState, ErrorState, InlineError, LoadingState } from "../components/common/States.jsx";
import { LabelBadge, StatusBadge } from "../components/common/Badges.jsx";
import DisclaimerBanner from "../components/common/DisclaimerBanner.jsx";
import AuthedImage from "../components/common/AuthedImage.jsx";
import MicroscopyViewer from "../components/Visualizations/MicroscopyViewer.jsx";
import { PatientRiskPanel } from "../components/risk/RiskPanel.jsx";
import { FutureStagePanel } from "../components/risk/FutureStage.jsx";
import { LABELS, LABEL_COLORS, REVIEW_TEXT, STAGES, STAGE_COLORS, STAGE_NAMES, STAGE_SHORT, fmtDate, pct } from "../utils/format.js";

export default function DiagnosisResults() {
  const { id } = useParams();
  const { user } = useAuth();
  const navigate = useNavigate();
  const [analysis, setAnalysis] = useState(null);
  const [result, setResult] = useState(null);
  const [vis, setVis] = useState(null);
  const [error, setError] = useState(null);
  const [actionError, setActionError] = useState(null);
  const [selectedId, setSelectedId] = useState(null);
  const [fieldId, setFieldId] = useState(null);
  const [tab, setTab] = useState("cells");
  const [reportBusy, setReportBusy] = useState(false);
  const pollRef = useRef(null);

  const load = useCallback(async () => {
    setError(null);
    try {
      const a = await api.getAnalysis(id);
      setAnalysis(a);
      if (a.status === "completed" || a.status === "reviewed") {
        const [r, v] = await Promise.all([api.getResult(id), api.getVisualization(id).catch(() => null)]);
        setResult(r);
        setVis(v);
        setFieldId(r.key_image_id ?? null);
      }
      return a;
    } catch (err) {
      setError(err);
      return null;
    }
  }, [id]);

  useEffect(() => {
    load().then((a) => a?.status === "processing" && startPolling());
    return () => clearInterval(pollRef.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [load]);

  function startPolling() {
    clearInterval(pollRef.current);
    pollRef.current = setInterval(async () => {
      const a = await load();
      if (!a || a.status !== "processing") clearInterval(pollRef.current);
    }, 2000);
  }

  const run = async () => {
    setActionError(null);
    try {
      await api.runAnalysis(id);
      setAnalysis((a) => ({ ...a, status: "processing" }));
      startPolling();
    } catch (err) {
      setActionError(err);
    }
  };

  const makeReport = async () => {
    setActionError(null);
    setReportBusy(true);
    try {
      const rep = await api.createReport(id);
      await api.downloadReport(rep);
    } catch (err) {
      setActionError(err);
    } finally {
      setReportBusy(false);
    }
  };

  const remove = async () => {
    if (!window.confirm(`Delete analysis #${id}? It will be hidden from all lists (kept in the audit log).`)) return;
    try {
      await api.deleteAnalysis(id);
      navigate("/analyses");
    } catch (err) {
      setActionError(err);
    }
  };

  if (error) return <div className="page"><ErrorState error={error} onRetry={load} /></div>;
  if (!analysis) return <div className="page"><LoadingState /></div>;

  const hasResult = !!result;
  const fields = result?.fields || [];
  const field = fields.find((f) => f.image_id === fieldId);
  const viewerImages = field ? { original: field.original, overlay: field.overlay, heatmap: field.heatmap, preview: field.preview }
    : result?.images;
  const showField = async (fid) => {
    if (fid === fieldId) return;
    setFieldId(fid);
    setSelectedId(null);
    setVis(await api.getVisualization(analysis.id, fid).catch(() => null));
  };
  const canRun = can(user, "writePatients") && ["uploaded", "failed", "completed"].includes(analysis.status)
    && analysis.images.length > 0;

  return (
    <div className="page">
      <Link to="/analyses" className="back"><ArrowLeft size={16} aria-hidden="true" /> Analyses</Link>
      <header className="page-head">
        <div>
          <p className="eyebrow">
            <Link to={`/patients/${analysis.patient_id}`}>{analysis.patient_name} · {analysis.patient_code}</Link>
          </p>
          <h1>Analysis #{analysis.id} <StatusBadge status={analysis.status} /></h1>
          <p className="muted small">
            Created {fmtDate(analysis.created_at, true)}
            {analysis.specimen && <> · {analysis.specimen.specimen_type.replace("_", " ")} collected {fmtDate(analysis.specimen.collection_date)}</>}
          </p>
        </div>
        <div className="actions">
          {canRun && (
            <button type="button" className="btn secondary" onClick={run}>
              <Play size={16} aria-hidden="true" /> {analysis.status === "completed" ? "Re-run" : "Run analysis"}
            </button>
          )}
          {hasResult && can(user, "writePatients") && (
            <button type="button" className="btn primary" onClick={makeReport} disabled={reportBusy}>
              <FileDown size={16} aria-hidden="true" /> {reportBusy ? "Generating…" : "Generate PDF report"}
            </button>
          )}
          {can(user, "admin") && (
            <button type="button" className="icon-btn danger" onClick={remove} aria-label="Delete analysis" title="Delete analysis">
              <Trash2 size={18} />
            </button>
          )}
        </div>
      </header>
      <InlineError error={actionError} />

      {!hasResult && (
        <section className="card">
          {analysis.status === "processing" && (
            <p className="processing" role="status"><Loader2 className="spin" aria-hidden="true" /> Analysis in progress…</p>
          )}
          {analysis.status === "pending" && (
            <EmptyState title="No image uploaded yet">Upload an image from the New analysis workflow.</EmptyState>
          )}
          {analysis.status === "uploaded" && (
            <EmptyState title="Image uploaded, analysis not run yet">Use “Run analysis” above.</EmptyState>
          )}
          {analysis.status === "failed" && (
            <div className="state error" role="alert">
              <AlertTriangle size={22} aria-hidden="true" />
              <strong>Analysis failed</strong>
              <p>{analysis.error_message}</p>
            </div>
          )}
          {analysis.images.length > 0 && (
            <div className="thumb">
              <AuthedImage path={`/api/files/images/${analysis.images[0].id}`} alt="Uploaded image" />
              <span className="muted small">
                {analysis.images[0].original_filename} · {analysis.images[0].width}×{analysis.images[0].height}px ·
                quality {analysis.images[0].quality?.score ?? "—"}/100
              </span>
            </div>
          )}
        </section>
      )}

      {!hasResult && <PatientRiskPanel patientId={analysis.patient_id} />}

      {hasResult && (
        <>
          <section className="result-grid">
            <FindingCard result={result} reviews={analysis.reviews} />
            <ReviewPanel analysis={analysis} result={result} canReview={can(user, "review")} onDone={load} />
          </section>

          {fields.length > 1 && <FieldStrip fields={fields} selected={fieldId} onSelect={showField} />}

          {vis ? (
            <MicroscopyViewer key={fieldId ?? "single"} data={vis} images={viewerImages} selectedId={selectedId}
              onSelect={setSelectedId} initialMode="3d"
              title={field && fields.length > 1 ? `3D cell visualization: ${field.filename}` : "3D cell visualization"} />
          ) : (
            <section className="card"><EmptyState title="Visualization data not available" /></section>
          )}

          <PatientRiskPanel patientId={analysis.patient_id} />
          <FutureStagePanel analysisId={analysis.id} />

          <section className="card">
            <div className="tabs" role="tablist" aria-label="Details">
              <button type="button" role="tab" aria-selected={tab === "cells"} className={tab === "cells" ? "active" : ""} onClick={() => setTab("cells")}>
                Detected cells ({vis?.cells.length ?? result.detections.length})
              </button>
              <button type="button" role="tab" aria-selected={tab === "audit"} className={tab === "audit" ? "active" : ""} onClick={() => setTab("audit")}>
                Audit history
              </button>
            </div>
            {tab === "cells" ? (
              <CellTable cells={vis?.cells || []} selectedId={selectedId} onSelect={setSelectedId} />
            ) : (
              <AuditTab id={analysis.id} />
            )}
          </section>
        </>
      )}
    </div>
  );
}

function FindingCard({ result, reviews }) {
  const review = reviews[reviews.length - 1];
  const finalLabel = review?.corrected_label || result.overall_label;
  return (
    <div className="card finding" style={{ "--c": LABEL_COLORS[result.overall_label] }}>
      <p className="eyebrow">AI-assisted finding</p>
      <h2 className="finding-label">{LABELS[result.overall_label]}</h2>
      <p>
        Calibrated confidence <strong>{pct(result.overall_confidence)}</strong>
        {result.uncertain && <span className="badge warn">Uncertain: manual review required</span>}
      </p>
      {result.stage_probabilities && <StageScale stage={result.overall_stage} probs={result.stage_probabilities} counts={result.stage_counts} />}
      <ul className="prob-bars" aria-label="Class probabilities (mean across cells)">
        {Object.entries(result.class_probabilities).map(([k, v]) => (
          <li key={k}>
            <span>{LABELS[k]}</span>
            <div className="bar" aria-hidden="true"><div style={{ width: `${v * 100}%`, background: LABEL_COLORS[k] }} /></div>
            <strong>{pct(v)}</strong>
          </li>
        ))}
      </ul>
      <p className="muted small">
        Cells: {Object.entries(result.cell_counts).filter(([, n]) => n).map(([k, n]) => `${n} ${LABELS[k].toLowerCase()}`).join(", ")}
      </p>
      {review && (
        <p className="review-line">
          <strong>{REVIEW_TEXT[review.decision]}</strong> by {review.reviewer_name} · {fmtDate(review.created_at, true)}
          {review.corrected_label && <> · final: <LabelBadge label={finalLabel} /></>}
        </p>
      )}
      <dl className="details compact">
        <dt>Model</dt><dd>{result.model ? `${result.model.name} v${result.model.version}` : "—"}</dd>
        <dt>Inference</dt><dd>{result.model?.inference_ms ? `${Math.round(result.model.inference_ms)} ms` : "—"}</dd>
        <dt>Checksum</dt><dd className="mono">{result.model?.sha256?.slice(0, 16) ?? "—"}…</dd>
      </dl>
      <DisclaimerBanner />
    </div>
  );
}

function StageScale({ stage, probs, counts }) {
  return (
    <div className="stage-scale">
      <p className="stage-title">
        Lesion stage (Bethesda): <strong>{stage ? `${STAGE_SHORT[stage]}: ${STAGE_NAMES[stage]}` : "not determined (uncertain)"}</strong>
      </p>
      <ol className="stage-steps" aria-label="Bethesda scale from negative to carcinoma">
        {STAGES.map((s) => (
          <li key={s} className={s === stage ? "current" : ""} style={{ "--c": STAGE_COLORS[s] }}
            aria-current={s === stage ? "step" : undefined}>
            <span className="stage-name">{STAGE_SHORT[s]}</span>
            <span className="stage-prob">{pct(probs[s])}</span>
            {counts && <span className="stage-count">{counts[s]} cells</span>}
          </li>
        ))}
      </ol>
      <p className="muted small">Cell-level cytology category, not a FIGO cancer stage.</p>
    </div>
  );
}

function ReviewPanel({ analysis, result, canReview, onDone }) {
  const [decision, setDecision] = useState("confirmed");
  const [corrected, setCorrected] = useState("");
  const [comments, setComments] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState(null);

  const submit = async (e) => {
    e.preventDefault();
    if (decision === "rejected" && !comments.trim()) return setError(new Error("Please explain why you are rejecting the AI finding."));
    setBusy(true);
    setError(null);
    try {
      await api.reviewAnalysis(analysis.id, { decision, corrected_label: corrected || null, comments: comments.trim() || null });
      setComments("");
      setCorrected("");
      await onDone();
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="card">
      <h2>Clinician review</h2>
      {analysis.reviews.length > 0 && (
        <ol className="review-history">
          {analysis.reviews.map((r) => (
            <li key={r.id}>
              <strong>{REVIEW_TEXT[r.decision]}</strong> · {r.reviewer_name} · {fmtDate(r.created_at, true)}
              {r.corrected_label && <div>Corrected to: <LabelBadge label={r.corrected_label} /></div>}
              {r.comments && <p className="pre">{r.comments}</p>}
            </li>
          ))}
        </ol>
      )}
      {!canReview ? (
        <p className="muted">Only clinicians and administrators can review findings.</p>
      ) : (
        <form onSubmit={submit}>
          <fieldset className="radio-row">
            <legend>Decision</legend>
            {[["confirmed", "Confirm"], ["rejected", "Reject"], ["needs_follow_up", "Needs follow-up"]].map(([v, l]) => (
              <label key={v} className="radio">
                <input type="radio" name="decision" value={v} checked={decision === v} onChange={() => setDecision(v)} /> {l}
              </label>
            ))}
          </fieldset>
          <label htmlFor="corrected">Corrected finding (optional)</label>
          <select id="corrected" value={corrected} onChange={(e) => setCorrected(e.target.value)}>
            <option value="">Keep AI finding ({LABELS[result.overall_label]})</option>
            {Object.entries(LABELS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
          </select>
          <label htmlFor="comments">Comments</label>
          <textarea id="comments" rows={3} value={comments} maxLength={4000} onChange={(e) => setComments(e.target.value)} />
          <InlineError error={error} />
          <button className="btn primary" disabled={busy}>{busy ? "Saving…" : analysis.reviews.length ? "Add review" : "Submit review"}</button>
        </form>
      )}
    </div>
  );
}

function FieldStrip({ fields, selected, onSelect }) {
  const total = fields.reduce((n, f) => n + f.cells, 0);
  return (
    <section className="card">
      <h2>Images ({fields.length})</h2>
      <p className="muted small">
        The finding combines all {total} cells from {fields.length} images. Choose an image to see its cells,
        heatmap and 3D view; the most severe one opens first.
      </p>
      <ul className="field-strip">
        {fields.map((f) => (
          <li key={f.image_id}>
            <button type="button" aria-pressed={f.image_id === selected} onClick={() => onSelect(f.image_id)}>
              <AuthedImage path={f.preview} alt="" />
              <span title={f.filename}>{f.filename}</span>
              <LabelBadge label={f.overall_label} />
              <span className="muted">{f.abnormal_cells} of {f.cells} cells abnormal</span>
            </button>
          </li>
        ))}
      </ul>
    </section>
  );
}

function CellTable({ cells, selectedId, onSelect }) {
  if (!cells.length) return <EmptyState title="No cells detected" />;
  const hasStage = cells.some((c) => c.stage);
  return (
    <div className="table-wrap">
      <table>
        <thead><tr><th>Cell</th><th>Finding</th>{hasStage && <th>Bethesda stage</th>}<th>Confidence</th><th>Normal</th><th>Low-grade</th><th>High-grade</th><th>Box (x, y, w, h)</th></tr></thead>
        <tbody>
          {cells.map((c) => (
            <tr key={c.id} className={`clickable ${c.id === selectedId ? "selected" : ""}`} onClick={() => onSelect(c.id === selectedId ? null : c.id)}
              aria-selected={c.id === selectedId}>
              <td><button type="button" className="link-btn" onClick={(e) => { e.stopPropagation(); onSelect(c.id === selectedId ? null : c.id); }}>#{c.id}</button></td>
              <td><LabelBadge label={c.label} /></td>
              {hasStage && <td><span className="badge label" style={{ "--c": STAGE_COLORS[c.stage] }}><span className="dot" aria-hidden="true" />{STAGE_SHORT[c.stage]}</span></td>}
              <td>{pct(c.confidence)}</td>
              <td>{pct(c.probabilities.normal)}</td>
              <td>{pct(c.probabilities.low_grade)}</td>
              <td>{pct(c.probabilities.high_grade)}</td>
              <td className="mono small">{c.bbox.join(", ")}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function AuditTab({ id }) {
  const [events, setEvents] = useState(null);
  const [error, setError] = useState(null);
  const load = useCallback(() => {
    setError(null);
    api.getAudit(id).then(setEvents).catch(setError);
  }, [id]);
  useEffect(load, [load]);
  if (error) return <ErrorState error={error} onRetry={load} />;
  if (!events) return <LoadingState />;
  return (
    <ol className="timeline">
      {events.map((e) => (
        <li key={e.id}>
          <span className="time">{fmtDate(e.created_at, true)}</span>
          <strong>{e.action.replaceAll("_", " ")}</strong>
          {e.user_id && <span className="muted"> · user #{e.user_id}</span>}
          {e.details && <code className="small">{JSON.stringify(e.details)}</code>}
        </li>
      ))}
    </ol>
  );
}
