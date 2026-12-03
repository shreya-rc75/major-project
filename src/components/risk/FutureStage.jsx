import { useEffect, useState } from "react";
import api from "../../services/api.js";
import { pct, STAGE_COLORS, STAGE_NAMES, STAGE_SHORT } from "../../utils/format.js";

const STATES = ["NILM", "LSIL", "HSIL", "SCC"];

/** Stacked stage bars: today and 1, 3, 5, 10 years ahead. */
export function FutureStageChart({ data }) {
  const rows = [{ key: "now", label: "Now", probabilities: data.start_distribution }, ...data.horizons.map((h) => ({
    key: h.years, label: `In ${h.years} year${h.years > 1 ? "s" : ""}`, ...h,
  }))];
  return (
    <div className="future-stage">
      <ul className="future-rows" aria-label="Predicted stage distribution over time">
        {rows.map((r) => (
          <li key={r.key}>
            <span className="future-when">{r.label}</span>
            <div className="future-bar" role="img"
              aria-label={STATES.map((s) => `${STAGE_SHORT[s]} ${pct(r.probabilities[s])}`).join(", ")}>
              {STATES.map((s) => r.probabilities[s] > 0.0005 && (
                <span key={s} style={{ width: `${r.probabilities[s] * 100}%`, background: STAGE_COLORS[s] }}
                  title={`${STAGE_SHORT[s]}: ${pct(r.probabilities[s])}`}>
                  {r.probabilities[s] >= 0.12 ? STAGE_SHORT[s] : ""}
                </span>
              ))}
            </div>
            <span className="future-summary">
              {r.key === "now" ? <>Detected: <strong>{STAGE_SHORT[data.start_stage]}</strong></> : (
                <>Most likely <strong>{STAGE_SHORT[r.most_likely]}</strong> · HSIL or worse {pct(r.hsil_or_worse)}
                  · cancer {(r.cancer * 100).toFixed(1)}%</>
              )}
            </span>
          </li>
        ))}
      </ul>
      <ul className="future-legend" aria-hidden="true">
        {STATES.map((s) => (
          <li key={s}><i style={{ background: STAGE_COLORS[s] }} />{STAGE_SHORT[s]}: {STAGE_NAMES[s]}</li>
        ))}
      </ul>
      <p className="muted small">{data.risk_effect} {data.assumes}</p>
    </div>
  );
}

/** Future stage card for one analysis (uses the patient's latest risk assessment). */
export function FutureStagePanel({ analysisId, refreshKey }) {
  const [state, setState] = useState({ loading: true });
  useEffect(() => {
    let live = true;
    api.getProgression(analysisId)
      .then((data) => live && setState({ data }))
      .catch((error) => live && setState({ error }));
    return () => { live = false; };
  }, [analysisId, refreshKey]);
  return (
    <section className="card">
      <h2>Future stage prediction</h2>
      <p className="muted small">How the detected lesion is likely to develop if left untreated, adjusted for the patient's risk factors.</p>
      {state.loading && <p className="muted">Calculating…</p>}
      {state.error && <p className="muted">{state.error.message}</p>}
      {state.data && <FutureStageChart data={state.data} />}
    </section>
  );
}

/** Pick a current stage and see where it is likely to go (dashboard quick check). */
export function FutureStageQuick({ riskProbability }) {
  const [stage, setStage] = useState("LSIL");
  const [data, setData] = useState(null);
  const [error, setError] = useState(null);
  useEffect(() => {
    api.predictProgression(stage, riskProbability).then(setData).catch(setError);
  }, [stage, riskProbability]);
  return (
    <div className="future-quick">
      <label>
        Future stage if today's smear shows{" "}
        <select value={stage} onChange={(e) => setStage(e.target.value)}>
          {["NILM", "ASCUS", "LSIL", "ASCH", "HSIL"].map((s) => <option key={s} value={s}>{STAGE_SHORT[s]}</option>)}
        </select>
      </label>
      {error && <p className="muted">{error.message}</p>}
      {data && <FutureStageChart data={data} />}
    </div>
  );
}
