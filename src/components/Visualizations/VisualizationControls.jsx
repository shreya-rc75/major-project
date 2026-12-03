import { Crosshair, RotateCcw } from "lucide-react";

export default function VisualizationControls({ mode, settings, onChange, onReset, hasStage, selectedId, onFocus }) {
  const set = (k) => (e) => onChange({ ...settings, [k]: e.target.type === "checkbox" ? e.target.checked : Number(e.target.value) });
  return (
    <div className="viz-controls" role="group" aria-label="Visualization controls">
      {hasStage && (
        <label className="range">Colour by
          <select value={settings.colorBy} onChange={(e) => onChange({ ...settings, colorBy: e.target.value })}>
            <option value="stage">Bethesda stage</option>
            <option value="grade">Grade</option>
          </select>
        </label>
      )}
      <button type="button" className={`btn small ${!settings.showNormal && settings.showAbnormal ? "primary" : "ghost"}`}
        aria-pressed={!settings.showNormal && settings.showAbnormal}
        onClick={() => onChange({ ...settings, showNormal: !(settings.showAbnormal && !settings.showNormal) ? false : true, showAbnormal: true })}>
        Abnormal cells only
      </button>
      <label className="check"><input type="checkbox" checked={settings.showNormal} onChange={set("showNormal")} /> Normal / inconclusive</label>
      <label className="check"><input type="checkbox" checked={settings.showAbnormal} onChange={set("showAbnormal")} /> Abnormal</label>
      <label className="range">Cell opacity
        <input type="range" min="0.1" max="1" step="0.05" value={settings.opacity} onChange={set("opacity")} />
      </label>
      {mode === "2d" && (
        <label className="range">Heatmap
          <input type="range" min="0" max="1" step="0.05" value={settings.heatmap} onChange={set("heatmap")} />
        </label>
      )}
      {mode === "3d" && (
        <>
          <label className="range">Elevation
            <input type="range" min="0" max="0.3" step="0.01" value={settings.elevation} onChange={set("elevation")} />
          </label>
          <label className="range">Mesh density
            <select value={settings.density} onChange={set("density")}>
              <option value={32}>Low (32)</option>
              <option value={64}>Medium (64)</option>
              <option value={128}>High (128)</option>
            </select>
          </label>
          <button type="button" className="btn ghost small" onClick={onFocus} disabled={!selectedId}
            title={selectedId ? "Fly the camera to the selected cell" : "Select a cell first"}>
            <Crosshair size={14} aria-hidden="true" /> Focus selected cell
          </button>
          <button type="button" className="btn ghost small" onClick={onReset}>
            <RotateCcw size={14} aria-hidden="true" /> Reset view
          </button>
        </>
      )}
    </div>
  );
}
