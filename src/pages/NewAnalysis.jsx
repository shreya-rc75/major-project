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
  const [uploads, setUploads] = useState([]);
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
        <ImageStep patient={patient} specimen={specimen} analysis={analysis} items={uploads} setItems={setUploads}
          onCreated={setAnalysis} onBack={() => setStep(1)} onNext={() => setStep(3)} />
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

const MAX_IMAGES = 12;

export function ImageStep({ patient, specimen, analysis, items, setItems, onCreated, onBack, onNext }) {
  const [error, setError] = useState(null);
  const [dragging, setDragging] = useState(false);
  const inputRef = useRef(null);
  const analysisRef = useRef(analysis);
  const busy = items.some((it) => it.status === "uploading" || it.status === "queued");
  const done = items.filter((it) => it.status === "done");

  const patch = (key, changes) => setItems((list) => list.map((it) => (it.key === key ? { ...it, ...changes } : it)));

  const creating = useRef(null);
  const ensureAnalysis = async () => {
    if (analysisRef.current) return analysisRef.current;
    if (!creating.current) {  // two quick drops share one new analysis
      const sp = Object.fromEntries(Object.entries(specimen).map(([k, v]) => [k, v === "" ? null : v]));
      creating.current = api.createAnalysis({ patient_id: patient.id, specimen: sp })
        .then((a) => { analysisRef.current = a; onCreated(a); return a; })
        .finally(() => { creating.current = null; });
    }
    return creating.current;
  };

  const addFiles = async (fileList) => {
    setError(null);
    const files = Array.from(fileList || []);
    const room = MAX_IMAGES - items.filter((it) => it.status !== "error").length;
    if (files.length > room) setError(new Error(`An analysis can hold ${MAX_IMAGES} images; ${files.length - Math.max(room, 0)} not added.`));
    const fresh = files.slice(0, Math.max(room, 0)).map((file) => {
      const problem = validateImageFile(file);
      return {
        key: `${file.name}-${file.size}-${Math.random().toString(36).slice(2)}`,
        file, name: file.name,
        // Browsers can't preview TIFF; the server preview appears on the results page.
        preview: problem || /tiff?$/i.test(file.name) || file.type === "image/tiff" ? null : URL.createObjectURL(file),
        status: problem ? "error" : "queued", error: problem, progress: 0,
      };
    });
    if (!fresh.length) return;
    setItems((list) => [...list, ...fresh]);
    let a;
    try {
      a = await ensureAnalysis();
    } catch (err) {
      fresh.forEach((it) => it.status === "queued" && patch(it.key, { status: "error", error: err.message }));
      return;
    }
    for (const it of fresh.filter((x) => x.status === "queued")) {  // one at a time: clear progress, gentle on the server
      patch(it.key, { status: "uploading" });
      try {
        const up = await api.uploadImage(a.id, it.file, (p) => patch(it.key, { progress: p }));
        patch(it.key, { status: "done", upload: up, progress: 100 });
      } catch (err) {
        patch(it.key, { status: "error", error: err.message });
      }
    }
  };

  const remove = async (it) => {
    setError(null);
    try {
      if (it.status === "done") await api.deleteImage(analysisRef.current.id, it.upload.image.id);
      if (it.preview) URL.revokeObjectURL(it.preview);
      setItems((list) => list.filter((x) => x.key !== it.key));
    } catch (err) {
      setError(err);
    }
  };

  return (
    <section className="card">
      <p className="eyebrow">{patient.full_name} · {patient.patient_code}</p>
      <h2>Upload microscopy images</h2>
      <p className="muted small">
        Add one image or several fields from the same slide. All images are analysed together for one result.
      </p>
      <div
        className={`dropzone ${dragging ? "dragging" : ""}`}
        role="button"
        tabIndex={0}
        onClick={() => inputRef.current?.click()}
        onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && inputRef.current?.click()}
        onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
        onDragLeave={() => setDragging(false)}
        onDrop={(e) => { e.preventDefault(); setDragging(false); addFiles(e.dataTransfer.files); }}
      >
        <input ref={inputRef} type="file" multiple accept=".jpg,.jpeg,.png,.tif,.tiff,image/jpeg,image/png,image/tiff"
          hidden data-testid="file-input" onChange={(e) => { addFiles(e.target.files); e.target.value = ""; }} />
        <ImageUp size={36} aria-hidden="true" />
        <strong>{items.length ? "Add more images" : "Drop images here or click to choose"}</strong>
        <span className="muted small">JPEG, PNG or TIFF · max 20 MB each · up to {MAX_IMAGES} images</span>
      </div>
      <InlineError error={error} />

      {items.length > 0 && (
        <ul className="upload-list" aria-label="Uploaded images">
          {items.map((it) => {
            const q = it.upload?.image.quality;
            const warn = it.upload?.warnings?.length > 0;
            return (
              <li key={it.key} className={`upload-item ${it.status}`}>
                <div className="upload-thumb">
                  {it.preview ? <img src={it.preview} alt="" /> : <ImageUp size={22} aria-hidden="true" />}
                </div>
                <div className="upload-info">
                  <strong title={it.name}>{it.name}</strong>
                  {(it.status === "uploading" || it.status === "queued") && (
                    <div className="progress" role="progressbar" aria-label={`Uploading ${it.name}`}
                      aria-valuenow={it.progress} aria-valuemin={0} aria-valuemax={100}>
                      <div style={{ width: `${it.progress}%` }} />
                    </div>
                  )}
                  {it.status === "error" && <span className="upload-error">{it.error}</span>}
                  {it.status === "done" && (
                    <span className={`small ${warn ? "upload-warn" : "upload-ok"}`}>
                      {warn ? <AlertTriangle size={14} aria-hidden="true" /> : <CheckCircle2 size={14} aria-hidden="true" />}
                      {" "}Quality {q?.score ?? "—"}/100 · {it.upload.image.width}×{it.upload.image.height}px
                      {warn && <> · {it.upload.warnings[0]}</>}
                    </span>
                  )}
                </div>
                <button type="button" className="btn ghost small" onClick={() => remove(it)}
                  disabled={it.status === "uploading" || it.status === "queued"} aria-label={`Remove ${it.name}`}>
                  Remove
                </button>
              </li>
            );
          })}
        </ul>
      )}
      {done.some((it) => it.upload.warnings.length) && (
        <p className="small muted">Images with a quality warning can still be analysed; replace them if you have sharper ones.</p>
      )}

      <div className="actions">
        <button type="button" className="btn ghost" onClick={onBack} disabled={!!analysis}>Back</button>
        <button type="button" className="btn primary" disabled={!done.length || busy} onClick={onNext}>
          {busy ? "Uploading…" : `Continue with ${done.length} image${done.length === 1 ? "" : "s"}`}
        </button>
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
        Every uploaded image will be segmented into cells, each cell classified with a calibrated confidence, and an attention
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
