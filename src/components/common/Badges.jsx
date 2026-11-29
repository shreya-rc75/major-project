import { LABELS, LABEL_COLORS, STATUS_TEXT } from "../../utils/format.js";

export function StatusBadge({ status }) {
  return <span className={`badge status-${status}`}>{STATUS_TEXT[status] || status}</span>;
}

export function LabelBadge({ label, uncertain }) {
  if (!label) return <span className="muted">—</span>;
  return (
    <span className="badge label" style={{ "--c": LABEL_COLORS[label] }}>
      <span className="dot" aria-hidden="true" />
      {LABELS[label] || label}
      {uncertain && label !== "inconclusive" ? " (uncertain)" : ""}
    </span>
  );
}
