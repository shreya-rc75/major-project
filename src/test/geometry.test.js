import { describe, expect, it } from "vitest";
import { resampleGrid, sampleElevation, scaleBar, toPlane, isVisible } from "../components/Visualizations/geometry.js";

describe("3D geometry helpers", () => {
  it("maps image pixels onto a unit-width plane", () => {
    expect(toPlane(0, 0, 200, 100)).toEqual([-0.5, 0.25]);
    expect(toPlane(200, 100, 200, 100)).toEqual([0.5, -0.25]);
  });
  it("block-averages the elevation grid for lower mesh density", () => {
    const grid = { rows: 4, cols: 4, values: [[0, 0, 1, 1], [0, 0, 1, 1], [1, 1, 0, 0], [1, 1, 0, 0]] };
    expect(resampleGrid(grid, 2).values).toEqual([[0, 1], [1, 0]]);
    expect(sampleElevation(grid, 199, 0, 200, 200)).toBe(1);
  });
  it("picks a sensible scale bar", () => {
    expect(scaleBar(0.201, 1500, 900).microns).toBe(100);
    expect(scaleBar(null, 1500, 900)).toBeNull();
  });
  it("filters normal vs abnormal cells", () => {
    expect(isVisible({ label: "high_grade" }, { showNormal: true, showAbnormal: false })).toBe(false);
    expect(isVisible({ label: "inconclusive" }, { showNormal: true, showAbnormal: false })).toBe(true);
  });
});
