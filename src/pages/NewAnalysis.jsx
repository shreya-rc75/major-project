import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { AlertTriangle, CheckCircle2, ImageUp, Loader2, Play, Search, UserPlus } from "lucide-react";
import api from "../services/api.js";
import PatientForm from "../components/PatientForm.jsx";
import { InlineError } from "../components/common/States.jsx";
import { RiskForm, RiskResult } from "../components/risk/RiskPanel.jsx";
import { fmtDate, validateImageFile } from "../utils/format.js";

const STEPS = ["Patient", "Specimen", "Image", "Risk factors", "Analysis"];

export default function NewAnalysis() {
  const [params] = useSearchParams();
  const navigate = useNavigate();
  const [step, setStep] = useState(0);
  const [patient, setPatient] = useState(null);
  const [specimen, setSpecimen] = useState({
    specimen_type: "pap_smear",
    collection_date: new Date().toISOString().slice(0, 10),
    collected_by: "",
    notes: "",
  });
  const [analysis, setAnalysis] = useState(null);
  const [upload, setUpload] = useState(null);
  const [risk, setRisk] = useState(null);

  // Pre-select a patient when coming from a patient page (?patient=ID)
  useEffect(() => {
    const id = params.get("patient");
    if (id) api.getPatient(id).then((p) => { setPatient(p); setStep(1); }).catch(() => {});
  }, [params]);

  return (
    <div className="page narrow">
      <header className="page-head"><h1>New analysis</h1></header>
      <ol className="stepper" aria-label="Progress">
        {STEPS.map((s, i) => (
          <li key={s} className={i === step ? "current" : i < step ? "done" : ""} aria-current={i === step ? "step" : undefined}>
            <span className="num">{i < step ? <CheckCircle2 size={16} /> : i + 1}</span>{s}
          </li>
        ))}
      </ol>

      {step === 0 && <PatientStep onSelect={(p) => { setPatient(p); setStep(1); }} />}
      {step === 1 && (
        <SpecimenStep patient={patient} value={specimen} onChange={setSpecimen}
          onBack={() => setStep(0)} onNext={() => setStep(2)} />
      )}
      {step === 2 && (
        <ImageStep patient={patient} specimen={specimen} analysis={analysis} upload={upload}
          onCreated={setAnalysis} onUploaded={setUpload} onBack={() => setStep(1)} onNext={() => setStep(3)} />
      )}
      {step === 3 && (
        <RiskStep patient={patient} assessment={risk} onSaved={setRisk}
          onBack={() => setStep(2)} onNext={() => setStep(4)} />
      )}
      {step === 4 && analysis && (
        <RunStep analysis={analysis} onDone={() => navigate(`/analyses/${analysis.id}`)} />
      )}
    </div>
  );
}

function PatientStep({ onSelect }) {
  const [q, setQ] = useState("");
  const [results, setResults] = useState(null);
  const [error, setError] = useState(null);
  const [registering, setRegistering] = useState(false);

  useEffect(() => {
    const t = setTimeout(() => {
      api.listPatients({ q, size: 8 }).then((r) => setResults(r.items)).catch(setError);
    }, 250);
    return () => clearTimeout(t);
  }, [q]);

  if (registering) {
    return (
      <section className="card">
        <h2>Register a new patient</h2>
        <PatientForm submitLabel="Register and continue" onCancel={() => setRegistering(false)}
          onSubmit={async (values) => onSelect(await api.createPatient(values))} />
      </section>
    );
  }
  return (
    <section className="card">
      <h2>Select patient</h2>
      <div className="search">
        <Search size={16} aria-hidden="true" />
        <input aria-label="Search patients" placeholder="Search by name or patient ID" value={q}
          onChange={(e) => setQ(e.target.value)} autoFocus />
      </div>
      <InlineError error={error} />
      <ul className="pick-list">
        {results?.map((p) => (
          <li key={p.id}>
            <button type="button" onClick={() => onSelect(p)}>
              <strong>{p.full_name}</strong>
              <span className="muted">{p.patient_code} · DOB {fmtDate(p.date_of_birth)}</span>
            </button>
          </li>
        ))}
        {results?.length === 0 && <li className="muted">No matching patients.</li>}
      </ul>
      <button type="button" className="btn secondary" onClick={() => setRegistering(true)}>
        <UserPlus size={16} aria-hidden="true" /> Register new patient
      </button>
    </section>
  );
}

function SpecimenStep({ patient, value, onChange, onBack, onNext }) {
  const set = (k) => (e) => onChange({ ...value, [k]: e.target.value });
  const future = value.collection_date && new Date(value.collection_date) > new Date();
  return (
    <section className="card">
      <p className="eyebrow">{patient.full_name} · {patient.patient_code}</p>
      <h2>Specimen details</h2>
      <div className="form-grid">
        <div className="field">
          <label htmlFor="sp-type">Specimen type</label>
          <select id="sp-type" value={value.specimen_type} onChange={set("specimen_type")}>
            <option value="pap_smear">Conventional Pap smear</option>
            <option value="liquid_based">Liquid-based cytology</option>
            <option value="other">Other</option>
          </select>
        </div>
        <div className="field">
          <label htmlFor="sp-date">Collection date</label>
          <input id="sp-date" type="date" max={new Date().toISOString().slice(0, 10)} value={value.collection_date}
            onChange={set("collection_date")} aria-invalid={future} />
          {future && <span className="field-error">Collection date cannot be in the future.</span>}
        </div>
        <div className="field">
          <label htmlFor="sp-by">Collected by</label>
          <input id="sp-by" value={value.collected_by} onChange={set("collected_by")} />
        </div>
      </div>
      <div className="field">
        <label htmlFor="sp-notes">Notes</label>
        <textarea id="sp-notes" rows={2} value={value.notes} onChange={set("notes")} />
      </div>
      <div className="actions">
        <button type="button" className="btn ghost" onClick={onBack}>Back</button>
        <button type="button" className="btn primary" disabled={future} onClick={onNext}>Continue</button>
      </div>
    </section>
  );
}

function RiskStep({ patient, assessment, onSaved, onBack, onNext }) {
  const [latest, setLatest] = useState(undefined); // undefined = loading, null = none
  const [editing, setEditing] = useState(false);

  useEffect(() => {
    api.listRiskAssessments(patient.id).then((rows) => setLatest(rows[0] || null)).catch(() => setLatest(null));
  }, [patient.id]);

  const shown = assessment || (!editing && latest);
  return (
    <section className="card">
      <p className="eyebrow">{patient.full_name} · {patient.patient_code}</p>
      <h2>Risk factors</h2>
      {latest === undefined ? <p className="muted">Loading…</p> : shown ? (
        <>
          <RiskResult result={shown.result} when={shown.created_at} />
          <div className="actions">
            <button type="button" className="btn ghost" onClick={onBack}>Back</button>
            <button type="button" className="btn secondary" onClick={() => { onSaved(null); setEditing(true); }}>
              Update risk factors
            </button>
            <button type="button" className="btn primary" onClick={onNext}>Continue to analysis</button>
          </div>
        </>
      ) : (
        <>
          <p className="muted">
            The image is uploaded. Now add the patient's clinical history: it gives the current and 5- and 10-year
            risk estimate shown next to the image results. Fields you don't know can stay empty.
          </p>
          <RiskForm patient={patient} submitLabel="Calculate risk" cancelLabel="Skip for now"
            onCancel={onNext} onDone={(a) => { onSaved(a); setLatest(a); setEditing(false); }} />
        </>
      )}
    </section>
  );
}

function ImageStep({ patient, specimen, analysis, upload, onCreated, onUploaded, onBack, onNext }) {
  const [file, setFile] = useState(null);
  const [preview, setPreview] = useState(null);
  const [error, setError] = useState(null);
  const [progress, setProgress] = useState(null);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef(null);

  useEffect(() => () => preview && URL.revokeObjectURL(preview), [preview]);

  const choose = (f) => {
    setError(null);
    const problem = validateImageFile(f);
    if (problem) {
      setFile(null);
      setPreview(null);
      return setError(new Error(problem));
    }
    setFile(f);
    // Browsers can't preview TIFF; show the file name instead.
    setPreview(/tiff?$/i.test(f.name) || f.type === "image/tiff" ? null : URL.createObjectURL(f));
  };

  const send = async () => {
    setError(null);
    setProgress(0);
    try {
      let a = analysis;
      if (!a) {
        const sp = Object.fromEntries(Object.entries(specimen).map(([k, v]) => [k, v === "" ? null : v]));
        a = await api.createAnalysis({ patient_id: patient.id, specimen: sp });
        onCreated(a);
      }
      onUploaded(await api.uploadImage(a.id, file, setProgress));
    } catch (err) {
      setError(err);
    } finally {
      setProgress(null);
    }
  };

  return (
    <section className="card">
      <p className="eyebrow">{patient.full_name} · {patient.patient_code}</p>
      <h2>Upload microscopy image</h2>
      <div
        className={`dropzone ${dragging ? "dragging" : ""}`}
        role="button"
        tabIndex={0}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); choose(e.dataTransfer.files[0]); }}
      >
        <input ref={inputRef} type="file" accept=".jpg,.jpeg,.png,.tif,.tiff,image/jpeg,image/png,image/tiff"
          hidden data-testid="file-input" onChange={(e) => choose(e.target.files[0])} />
        {preview ? <img src={preview} alt="Selected slide preview" /> : <ImageUp size={36} aria-hidden="true" />}
        <strong>{file ? file.name : "Drop an image here or click to choose"}</strong>
        <span className="muted small">JPEG, PNG or TIFF · max 20 MB</span>
      </div>

      {progress !== null && (
        <div className="progress" role="progressbar" aria-valuenow={progress} aria-valuemin={0} aria-valuemax={100}>
          <div style={{ width: `${progress}%` }} />
        </div>
      )}
      <InlineError error={error} />

      {upload && (
        <div className={`quality ${upload.warnings.length ? "warn" : "ok"}`}>
          {upload.warnings.length ? <AlertTriangle size={18} aria-hidden="true" /> : <CheckCircle2 size={18} aria-hidden="true" />}
          <div>
            <strong>Image quality: {upload.image.quality?.score ?? "—"}/100</strong>
            <span className="muted small">
              {" "}· {upload.image.width}×{upload.image.height}px · sharpness {upload.image.quality?.blur_variance}
              {" "}· brightness {upload.image.quality?.brightness}
            </span>
            {upload.warnings.map((w) => <p key={w}>{w}</p>)}
            {upload.warnings.length > 0 && <p className="small">You can upload a better image, or continue anyway.</p>}
          </div>
        </div>
      )}

      <div className="actions">
        <button type="button" className="btn ghost" onClick={onBack} disabled={!!analysis}>Back</button>
        <button type="button" className="btn secondary" disabled={!file || progress !== null} onClick={send}>
          {upload ? "Replace image" : "Upload"}
        </button>
        <button type="button" className="btn primary" disabled={!upload} onClick={onNext}>Continue</button>
      </div>
    </section>
  );
}

function RunStep({ analysis, onDone }) {
  const [status, setStatus] = useState("uploaded");
  const [error, setError] = useState(null);
  const timer = useRef(null);

  useEffect(() => () => clearInterval(timer.current), []);

  const poll = () => {
    timer.current = setInterval(async () => {
      try {
        const a = await api.getAnalysis(analysis.id);
        setStatus(a.status);
        if (a.status === "completed") {
          clearInterval(timer.current);
          onDone();
        } else if (a.status === "failed") {
          clearInterval(timer.current);
          setError(new Error(a.error_message || "Analysis failed"));
        }
      } catch (err) {
        clearInterval(timer.current);
        setError(err);
      }
    }, 2000);
  };

  const run = async () => {
    setError(null);
    try {
      await api.runAnalysis(analysis.id);
      setStatus("processing");
      poll();
    } catch (err) {
      setError(err);
    }
  };

  return (
    <section className="card center-card">
      <h2>Run AI analysis</h2>
      <p className="muted">
        The image will be segmented into cells, each cell classified with a calibrated confidence, and an attention
        heatmap generated. Results must be reviewed by a clinician.
      </p>
      {status === "processing" ? (
        <p className="processing" role="status"><Loader2 className="spin" aria-hidden="true" /> Analysing… this usually takes a few seconds.</p>
      ) : (
        <button type="button" className="btn primary big" onClick={run}>
          <Play size={18} aria-hidden="true" /> Run analysis
        </button>
      )}
      <InlineError error={error} />
      {error?.status === 503 && (
        <p className="muted small">
          The analysis and image are saved. Once the trained model is installed on the server, open the analysis and
          run it from there.
        </p>
      )}
      <Link to={`/analyses/${analysis.id}`}>Open analysis #{analysis.id}</Link>
    </section>
  );
}
