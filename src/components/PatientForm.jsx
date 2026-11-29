import { useState } from "react";
import { InlineError } from "./common/States.jsx";
import { validatePatient } from "../utils/validation.js";

const EMPTY = { full_name: "", date_of_birth: "", phone: "", email: "", address: "", hpv_status: "unknown", clinical_notes: "" };

/** Strip empty strings so optional fields are sent as null/omitted. */
function clean(v) {
  return Object.fromEntries(Object.entries(v).map(([k, val]) => [k, val === "" ? null : val]));
}

export default function PatientForm({ initial, onSubmit, submitLabel = "Save patient", onCancel }) {
  const [values, setValues] = useState({ ...EMPTY, ...Object.fromEntries(
    Object.entries(initial || {}).filter(([k]) => k in EMPTY).map(([k, v]) => [k, v ?? ""])) });
  const [errors, setErrors] = useState({});
  const [error, setError] = useState(null);
  const [busy, setBusy] = useState(false);
  const set = (k) => (e) => setValues((s) => ({ ...s, [k]: e.target.value }));

  const submit = async (e) => {
    e.preventDefault();
    const errs = validatePatient(values);
    setErrors(errs);
    if (Object.keys(errs).length) return;
    setBusy(true);
    setError(null);
    try {
      await onSubmit(clean(values));
    } catch (err) {
      setError(err);
    } finally {
      setBusy(false);
    }
  };

  const field = (k, label, props = {}) => (
    <div className="field">
      <label htmlFor={`pf-${k}`}>{label}</label>
      <input id={`pf-${k}`} value={values[k]} onChange={set(k)} aria-invalid={!!errors[k]}
        aria-describedby={errors[k] ? `pf-${k}-err` : undefined} {...props} />
      {errors[k] && <span id={`pf-${k}-err`} className="field-error">{errors[k]}</span>}
    </div>
  );

  return (
    <form onSubmit={submit} noValidate>
      <div className="form-grid">
        {field("full_name", "Full name *", { autoComplete: "off" })}
        {field("date_of_birth", "Date of birth", { type: "date", max: new Date().toISOString().slice(0, 10) })}
        {field("phone", "Phone", { type: "tel" })}
        {field("email", "Email", { type: "email" })}
        <div className="field">
          <label htmlFor="pf-hpv">HPV status</label>
          <select id="pf-hpv" value={values.hpv_status} onChange={set("hpv_status")}>
            <option value="unknown">Unknown</option>
            <option value="positive">Positive</option>
            <option value="negative">Negative</option>
          </select>
        </div>
        {field("address", "Address")}
      </div>
      <div className="field">
        <label htmlFor="pf-notes">Clinical notes</label>
        <textarea id="pf-notes" rows={3} value={values.clinical_notes} onChange={set("clinical_notes")} />
      </div>
      <InlineError error={error} />
      <div className="actions">
        {onCancel && <button type="button" className="btn ghost" onClick={onCancel}>Cancel</button>}
        <button className="btn primary" disabled={busy}>{busy ? "Saving…" : submitLabel}</button>
      </div>
    </form>
  );
}
