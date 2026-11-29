import { LABEL_COLORS, LABELS, pct } from "../../utils/format.js";
import { isVisible } from "./geometry.js";

/** SVG overlay of cell contours on top of the 2D image (same pixel coordinate system). */
export default function DetectionOverlay({ data, filters, opacity, selectedId, onSelect }) {
  const { width, height } = data.image;
  return (
    <svg className="detection-overlay" viewBox={`0 0 ${width} ${height}`} preserveAspectRatio="xMidYMid meet"
      role="group" aria-label="Detected cells">
      {data.cells.filter((c) => isVisible(c, filters)).map((c) => {
        const selected = c.id === selectedId;
        const color = LABEL_COLORS[c.label];
        return (
          <polygon
            key={c.id}
            points={c.contour.map(([x, y]) => `${x},${y}`).join(" ")}
            fill={color}
            fillOpacity={selected ? Math.min(1, opacity + 0.25) : opacity * 0.5}
            stroke={selected ? "#111827" : color}
            strokeWidth={Math.max(2, width / (selected ? 250 : 400))}
            tabIndex={0}
            role="button"
            aria-pressed={selected}
            aria-label={`Cell ${c.id}: ${LABELS[c.label]}, confidence ${pct(c.confidence)}`}
            onClick={() => onSelect(selected ? null : c.id)}
            onKeyDown={(e) => (e.key === "Enter" || e.key === " ") && onSelect(selected ? null : c.id)}
          >
            <title>{`Cell ${c.id}: ${LABELS[c.label]} (${pct(c.confidence)})`}</title>
          </polygon>
        );
      })}
    </svg>
  );
}
