import { useEffect, useState } from "react";
import { Activity, AlertTriangle, PlusCircle } from "lucide-react";
import api from "../../services/api.js";
import { can, useAuth } from "../../context/AuthContext.jsx";
import { EmptyState, ErrorState, InlineError, LoadingState } from "../common/States.jsx";
import Modal from "../common/Modal.jsx";
import { RISK_COLORS, RISK_TEXT, age as ageFromDob, fmtDate, pct } from "../../utils/format.js";

/** Risk assessment card on the patient page: latest result, projection, explanation, history. */
export default function RiskPanel({ patient }) {
  const { user } = useAuth();
  const [items, setItems] = useState(null);
  const [error, setError] = useState(null);
  const [open, setOpen] = useState(false);
  const [selected, setSelected] = useState(0);

  const load = () => {
    setError(null);
    api.listRiskAssessments(patient.id).then((rows) => { setItems(rows); setSelected(0); }).catch(setError);
  };
   
  useEffect(load, [patient.id]);

  const current = items?.[selected];
  return (
    <section className="card risk-panel">
      <div className="card-head">
        <h2><Activity size={20} aria-hidden="true" /> Risk prediction</h2>
        {can(user, "writePatients") && (
          <button type="button" className="btn secondary" onClick={() => setOpen(true)}>
            <PlusCircle size={16} aria-hidden="true" /> New risk assessment
          </button>
        )}
      </div>
      {error && <ErrorState error={error} onRetry={load} />}
      {!items && !error && <LoadingState />}
      {items?.length === 0 && (
        <EmptyState title="No risk assessment yet">
          Enter the patient's risk factors to estimate current and future risk.
        </EmptyState>
      )}
      {current && <RiskResult result={current.result} when={current.created_at} />}
      {items?.length > 1 && (
        <details className="history">
          <summary>History ({items.length} assessments)</summary>
          <ul className="plain-list">
            {items.map((a, i) => (
              <li key={a.id}>
                <button type="button" className={`link-btn ${i === selected ? "current" : ""}`} onClick={() => setSelected(i)}>
                  {fmtDate(a.created_at, true)}
                </button>{" "}
                · <RiskBadge category={a.category} /> {pct(a.probability)}
              </li>
            ))}
          </ul>
        </details>
      )}
      {open && (
        <Modal title="Risk assessment" wide onClose={() => setOpen(false)}>
          <RiskForm patient={patient} onDone={() => { setOpen(false); load(); }} onCancel={() => setOpen(false)} />
        </Modal>
      )}
    </section>
  );
}

/** RiskPanel for a patient known only by id (analysis page, dashboard). */
export function PatientRiskPanel({ patientId }) {
  const [patient, setPatient] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    api.getPatient(patientId).then(setPatient).catch(setError);
  }, [patientId]);
  if (error) return <section className="card"><ErrorState error={error} /></section>;
  if (!patient) return <section className="card"><LoadingState /></section>;
  return <RiskPanel patient={patient} />;
}

export function RiskBadge({ category }) {
  return (
    <span className="badge label" style={{ "--c": RISK_COLORS[category] }}>
      <span className="dot" aria-hidden="true" />
      {RISK_TEXT[category]} risk
    </span>
  );
}

export function RiskResult({ result, when }) {
  const points = [{ label: "Now", probability: result.probability, category: result.category },
    ...result.projections.map((p) => ({ label: `In ${p.years} years`, ...p }))];
  const max = Math.max(result.thresholds.high * 1.6, ...points.map((p) => p.probability)) * 1.05;
  const shown = result.contributions.filter((c) => Math.abs(c.effect) > 0.001).slice(0, 8);
  const maxEffect = Math.max(0.01, ...shown.map((c) => Math.abs(c.effect)));
  return (
    <div className="risk-result">
      <div className="risk-headline" style={{ "--c": RISK_COLORS[result.category] }}>
        <span className="risk-value">{pct(result.probability)}</span>
        <div>
          <RiskBadge category={result.category} />
          <p className="muted small">
            Estimated probability of a positive biopsy · population average {pct(result.baseline_probability)}
            {when && <> · assessed {fmtDate(when, true)}</>}
          </p>
        </div>
      </div>

      <h3>Future risk (if current exposures continue)</h3>
      <div className="projection" role="img"
        aria-label={points.map((p) => `${p.label}: ${pct(p.probability)} (${RISK_TEXT[p.category]})`).join(", ")}>
        <div className="threshold" style={{ bottom: `${(result.thresholds.moderate / max) * 100}%` }}>
          <span>moderate {pct(result.thresholds.moderate)}</span>
        </div>
        <div className="threshold high" style={{ bottom: `${(result.thresholds.high / max) * 100}%` }}>
          <span>high {pct(result.thresholds.high)}</span>
        </div>
        {points.map((p) => (
          <div key={p.label} className="proj-col">
            <div className="proj-bar" style={{ height: `${(p.probability / max) * 100}%`, background: RISK_COLORS[p.category] }}>
              <strong>{pct(p.probability)}</strong>
            </div>
            <span>{p.label}</span>
          </div>
        ))}
      </div>

      <h3>What drives this estimate</h3>
      <p className="muted small">Contribution of each factor compared with the average patient (SHAP values).</p>
      {shown.length === 0 ? <p className="muted">All factors are close to the population average.</p> : (
        <ul className="shap-list">
          {shown.map((c) => (
            <li key={c.name}>
              <span className="shap-label">{c.label}<span className="muted small"> = {c.value ?? "not given"}</span></span>
              <div className="shap-track" aria-hidden="true">
                <div className={`shap-bar ${c.effect > 0 ? "up" : "down"}`}
                  style={{ width: `${(Math.abs(c.effect) / maxEffect) * 50}%` }} />
              </div>
              <span className={`shap-text ${c.effect > 0 ? "up" : "down"}`}>{c.effect > 0 ? "raises" : "lowers"}</span>
            </li>
          ))}
        </ul>
      )}

      {result.warnings.map((w) => (
        <p key={w} className="risk-warning"><AlertTriangle size={16} aria-hidden="true" /> {w}</p>
      ))}
      <p className="muted small">
        {result.disclaimer} Model {result.model.name} v{result.model.version}: ROC-AUC {result.model.roc_auc}
        {" "}(95% CI {result.model.roc_auc_95ci.join("–")}), {result.model.validation}.
      </p>
    </div>
  );
}

const YES_NO = [["", "Unknown"], ["1", "Yes"], ["0", "No"]];
const FIELDS = [
  { name: "age", label: "Age (years) *", type: "number", min: 10, max: 100 },
  { name: "sexual_partners", label: "Number of sexual partners", type: "number", min: 0, max: 100 },
  { name: "first_intercourse_age", label: "Age at first intercourse", type: "number", min: 8, max: 60 },
  { name: "pregnancies", label: "Number of pregnancies", type: "number", min: 0, max: 20 },
  { name: "smokes", label: "Smoker (ever)", type: "yesno" },
  { name: "smoking_years", label: "Years of smoking", type: "number", min: 0, max: 80, dependsOn: "smokes" },
  { name: "packs_per_year", label: "Packs per year", type: "number", min: 0, max: 100, dependsOn: "smokes" },
  { name: "hormonal_contraceptives", label: "Hormonal contraceptives", type: "yesno" },
  { name: "hormonal_contraceptive_years", label: "Years on hormonal contraceptives", type: "number", min: 0, max: 50, dependsOn: "hormonal_contraceptives" },
  { name: "iud", label: "IUD", type: "yesno" },
  { name: "iud_years", label: "Years with IUD", type: "number", min: 0, max: 50, dependsOn: "iud" },
  { name: "std_history", label: "History of sexually transmitted infections", type: "yesno" },
  { name: "std_count", label: "Number of STIs", type: "number", min: 0, max: 20, dependsOn: "std_history" },
  { name: "hpv_history", label: "Previous HPV diagnosis / HPV positive", type: "yesno" },
  { name: "cin_history", label: "Previous CIN diagnosis", type: "yesno" },
];

export function RiskForm({ patient = {}, onDone, onCancel, cancelLabel = "Cancel", submitLabel = "Calculate risk", predictOnly = false }) {
  const [values, setValues] = useState(() => ({
    ...Object.fromEntries(FIELDS.map((f) => [f.name, ""])),
    age: ageFromDob(patient.date_of_birth) ?? "",
    hpv_history: patient.hpv_status === "positive" ? "1" : patient.hpv_status === "negative" ? "0" : "",
  }));
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setValues((v) => ({ ...v, [k]: e.target.value }));

  const submit = async (e) => {
    e.preventDefault();
    setError(null);
    const body = {};
    for (const f of FIELDS) {
      let v = values[f.name];
      if (f.dependsOn && values[f.dependsOn] === "0") v = "0"; // "No" to the parent question => 0 years
      if (v !== "" && v !== null) body[f.name] = Number(v);
    }
    if (body.age === undefined) return setError(new Error("Age is required."));
    setBusy(true);
    try {
      // predictOnly: estimate without saving (dashboard quick check)
      onDone(predictOnly ? { result: await api.predictRisk(body), created_at: null }
        : await api.createRiskAssessment(patient.id, body));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  return (
    <form onSubmit={submit} noValidate>
      <p className="muted small">Leave a field as Unknown or empty if it isn't known; the population median is used and
        the result says so.</p>
      <div className="form-grid">
        {FIELDS.map((f) => {
          const disabled = f.dependsOn && values[f.dependsOn] === "0";
          return (
            <div className="field" key={f.name}>
              <label htmlFor={`rf-${f.name}`}>{f.label}</label>
              {f.type === "yesno" ? (
                <select id={`rf-${f.name}`} value={values[f.name]} onChange={set(f.name)}>
                  {YES_NO.map(([v, l]) => <option key={v} value={v}>{l}</option>)}
                </select>
              ) : (
                <input id={`rf-${f.name}`} type="number" inputMode="decimal" min={f.min} max={f.max} step="any"
                  value={disabled ? "" : values[f.name]} disabled={disabled} onChange={set(f.name)} />
              )}
            </div>
          );
        })}
      </div>
      <InlineError error={error} />
      <div className="actions">
        {onCancel && <button type="button" className="btn ghost" onClick={onCancel}>{cancelLabel}</button>}
        <button className="btn primary" disabled={busy}>{busy ? "Calculating…" : submitLabel}</button>
      </div>
    </form>
  );
}
