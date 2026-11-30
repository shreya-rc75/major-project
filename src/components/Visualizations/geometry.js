/** Shared helpers for the 2D/3D viewers. Image pixels (x, y) map to a plane of width 1. */
import { LABEL_COLORS, STAGE_COLORS } from "../../utils/format.js";

/** Cell colour: by Bethesda stage when available and requested, otherwise by grade. */
export function colorOf(cell, colorBy) {
  if (colorBy === "stage" && cell.stage && cell.label !== "inconclusive") return STAGE_COLORS[cell.stage];
  return LABEL_COLORS[cell.label];
}

/** World position of a cell centre in the 3D scene (plane group is rotated -90° about X). */
export function cellWorldPosition(cell, image, elevationGrid, elevation) {
  const [cx, cy] = centroid(cell.contour);
  const [px, py] = toPlane(cx, cy, image.width, image.height);
  const z = sampleElevation(elevationGrid, cx, cy, image.width, image.height) * elevation;
  return [px, z, -py];
}

export const ABNORMAL = new Set(["low_grade", "high_grade"]);

export function isVisible(cell, { showNormal, showAbnormal }) {
  if (ABNORMAL.has(cell.label)) return showAbnormal;
  return showNormal; // normal + inconclusive
}

export function toPlane(x, y, width, height) {
  return [x / width - 0.5, (height / 2 - y) / width];
}

export function centroid(contour) {
  const n = contour.length || 1;
  const [sx, sy] = contour.reduce(([a, b], [x, y]) => [a + x, b + y], [0, 0]);
  return [sx / n, sy / n];
}

/** Block-average a rows×cols grid down to at most `target` cells on the longest side. */
export function resampleGrid(grid, target) {
  const { rows, cols, values } = grid;
  const f = Math.max(1, Math.round(Math.max(rows, cols) / target));
  if (f === 1) return grid;
  const r2 = Math.ceil(rows / f);
  const c2 = Math.ceil(cols / f);
  const out = [];
  for (let i = 0; i < r2; i += 1) {
    const row = [];
    for (let j = 0; j < c2; j += 1) {
      let sum = 0;
      let n = 0;
      for (let a = i * f; a < Math.min(rows, (i + 1) * f); a += 1) {
        for (let b = j * f; b < Math.min(cols, (j + 1) * f); b += 1) {
          sum += values[a][b];
          n += 1;
        }
      }
      row.push(sum / n);
    }
    out.push(row);
  }
  return { rows: r2, cols: c2, values: out };
}

/** Elevation (0..1) at an image pixel, nearest grid cell. */
export function sampleElevation(grid, x, y, width, height) {
  const r = Math.min(grid.rows - 1, Math.max(0, Math.floor((y / height) * grid.rows)));
  const c = Math.min(grid.cols - 1, Math.max(0, Math.floor((x / width) * grid.cols)));
  return grid.values[r][c];
}

/** A "nice" scale-bar length in microns for the displayed width. */
export function scaleBar(micronsPerPixel, imageWidthPx, displayWidthPx) {
  if (!micronsPerPixel || !displayWidthPx) return null;
  const micronsAcross = micronsPerPixel * imageWidthPx;
  const target = micronsAcross / 5;
  const nice = [1, 2, 5, 10, 20, 50, 100, 200, 500, 1000].find((v) => v >= target) || 1000;
  return { microns: nice, px: (nice / micronsAcross) * displayWidthPx };
}
