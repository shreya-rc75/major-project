import { Suspense, lazy, useEffect, useRef, useState } from "react";
import useAuthedImage from "../../hooks/useAuthedImage.js";
import { LABEL_COLORS, LABELS, STAGES, STAGE_COLORS, STAGE_NAMES, STAGE_SHORT, pct } from "../../utils/format.js";
import { LoadingState } from "../common/States.jsx";
import DetectionOverlay from "./DetectionOverlay.jsx";
import VisualizationControls from "./VisualizationControls.jsx";
import { scaleBar } from "./geometry.js";

// three.js is large: only load it when the 3D tab is opened.
const CellSurface3D = lazy(() => import("./CellSurface3D.jsx"));

function webglAvailable() {
  try {
    const c = document.createElement("canvas");
    return !!(window.WebGLRenderingContext && (c.getContext("webgl2") || c.getContext("webgl")));
  } catch {
    return false;
  }
}

export default function MicroscopyViewer({ data, images, selectedId, onSelect, initialMode = "2d", title = "Cell visualization" }) {
  const [mode, setMode] = useState(() => (initialMode === "3d" && webglAvailable() ? "3d" : "2d"));
  const hasStage = data.cells.some((c) => c.stage);
  const [settings, setSettings] = useState({
    showNormal: true, showAbnormal: true, opacity: 0.6, heatmap: 0, elevation: 0.12, density: 64,
    colorBy: hasStage ? "stage" : "grade",
  });
  const preview = useAuthedImage(images.preview || images.original);
  const heatmap = useAuthedImage(images.heatmap);
  const ref3d = useRef(null);
  const frameRef = useRef(null);
  const [frameWidth, setFrameWidth] = useState(0);

  useEffect(() => {
    if (!frameRef.current) return undefined;
    const ro = new ResizeObserver(([entry]) => setFrameWidth(entry.contentRect.width));
    ro.observe(frameRef.current);
    return () => ro.disconnect();
  }, [mode]);

  const bar = scaleBar(data.image.microns_per_pixel, data.image.width, frameWidth);
  const counts = data.cells.reduce((acc, c) => ({ ...acc, [c.label]: (acc[c.label] || 0) + 1 }), {});
  const stageCounts = data.cells.reduce((acc, c) => (c.stage && c.label !== "inconclusive" ? { ...acc, [c.stage]: (acc[c.stage] || 0) + 1 } : acc), {});
  const selected = data.cells.find((c) => c.id === selectedId);
  const byStage = settings.colorBy === "stage" && hasStage;

  return (
    <section className="card viewer">
      <div className="card-head">
        <h2>{title}</h2>
        <div className="tabs" role="tablist" aria-label="View mode">
          <button type="button" role="tab" aria-selected={mode === "2d"} className={mode === "2d" ? "active" : ""}
            onClick={() => setMode("2d")}>2D</button>
          <button type="button" role="tab" aria-selected={mode === "3d"} className={mode === "3d" ? "active" : ""}
            onClick={() => setMode("3d")}>3D</button>
        </div>
      </div>

      <VisualizationControls mode={mode} settings={settings} onChange={setSettings} onReset={() => ref3d.current?.reset()}
        hasStage={hasStage} selectedId={selectedId} onFocus={() => ref3d.current?.focus(selectedId)} />

      {mode === "2d" ? (
        <div className="frame-2d" ref={frameRef} style={{ aspectRatio: `${data.image.width} / ${data.image.height}` }}>
          {preview.src ? <img src={preview.src} alt="Microscopy image" /> : <div className="img-loading" />}
          {heatmap.src && settings.heatmap > 0 && (
            <img src={heatmap.src} alt="" aria-hidden="true" className="layer" style={{ opacity: settings.heatmap }} />
          )}
          <DetectionOverlay data={data} filters={settings} opacity={settings.opacity} selectedId={selectedId} onSelect={onSelect} />
          {bar && (
            <div className="scale-bar" style={{ width: bar.px }} aria-label={`Scale bar ${bar.microns} micrometres`}>
              <span>{bar.microns} µm</span>
            </div>
          )}
        </div>
      ) : !webglAvailable() ? (
        <p className="inline-error">Your browser does not support WebGL, so the 3D view is unavailable. Use the 2D view.</p>
      ) : (
        <Suspense fallback={<LoadingState label="Loading 3D viewer…" />}>
          <CellSurface3D ref={ref3d} data={data} textureUrl={preview.src} settings={settings}
            selectedId={selectedId} onSelect={onSelect} />
        </Suspense>
      )}

      <div className="legend" aria-label="Legend">
        {byStage
          ? [...STAGES.map((s) => (
              <span key={s}><i style={{ background: STAGE_COLORS[s] }} aria-hidden="true" />{STAGE_SHORT[s]} ({stageCounts[s] || 0})</span>
            )), <span key="inc"><i style={{ background: LABEL_COLORS.inconclusive }} aria-hidden="true" />Inconclusive ({counts.inconclusive || 0})</span>]
          : Object.entries(LABELS).map(([k, v]) => (
              <span key={k}><i style={{ background: LABEL_COLORS[k] }} aria-hidden="true" />{v} ({counts[k] || 0})</span>
            ))}
      </div>
      {selected && (
        <div className="cell-detail" aria-live="polite">
          <strong>Cell #{selected.id}</strong>: {LABELS[selected.label]}
          {selected.stage && <> · {STAGE_SHORT[selected.stage]} ({STAGE_NAMES[selected.stage]})</>} · confidence {pct(selected.confidence)}
          {selected.stage_probabilities && (
            <ul className="mini-bars">
              {STAGES.map((s) => (
                <li key={s}>
                  <span>{STAGE_SHORT[s]}</span>
                  <div className="bar" aria-hidden="true"><div style={{ width: `${selected.stage_probabilities[s] * 100}%`, background: STAGE_COLORS[s] }} /></div>
                  <span>{pct(selected.stage_probabilities[s])}</span>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}
      <p className="muted small">{data.note} Elevation reflects stain darkness (nuclei appear raised).</p>

      {/* Text alternative for screen readers */}
      <table className="sr-only">
        <caption>Detected cells</caption>
        <thead><tr><th>Cell</th><th>Finding</th><th>Stage</th><th>Confidence</th></tr></thead>
        <tbody>
          {data.cells.map((c) => <tr key={c.id}><td>{c.id}</td><td>{LABELS[c.label]}</td><td>{c.stage ? STAGE_SHORT[c.stage] : "—"}</td><td>{pct(c.confidence)}</td></tr>)}
        </tbody>
      </table>
    </section>
  );
}
