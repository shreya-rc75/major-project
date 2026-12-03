import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FutureStagePanel } from "../components/risk/FutureStage.jsx";
import { mockFetch } from "./helpers.js";

const PROG = {
  start_stage: "HSIL",
  start_distribution: { NILM: 0, LSIL: 0, HSIL: 1, SCC: 0 },
  risk_probability: 0.3, risk_multiplier: 3, risk_effect: "Risk factors speed up progression (3.0x the average rate).",
  assumes: "No treatment and no further screening.",
  horizons: [1, 3, 5, 10].map((years, i) => ({
    years, most_likely: i === 3 ? "SCC" : "HSIL", hsil_or_worse: 0.9 - i * 0.05, cancer: 0.07 * (i + 1),
    probabilities: { NILM: 0.05 + i * 0.02, LSIL: 0.03, HSIL: 0.85 - i * 0.1, SCC: 0.07 * (i + 1) },
  })),
};

describe("FutureStagePanel", () => {
  it("shows the stage now and at 1, 3, 5 and 10 years", async () => {
    mockFetch({ "GET /api/analyses/7/progression": () => [200, PROG] });
    render(<FutureStagePanel analysisId={7} />);
    expect(await screen.findByText("In 10 years")).toBeInTheDocument();
    expect(screen.getByText("Now")).toBeInTheDocument();
    expect(screen.getAllByRole("img")).toHaveLength(5);
    expect(screen.getByText(/speed up progression/)).toBeInTheDocument();
  });

  it("explains when there is no starting stage", async () => {
    mockFetch({ "GET /api/analyses/8/progression": () => [409, { error: { code: "inconclusive", message: "The image result is inconclusive" } }] });
    render(<FutureStagePanel analysisId={8} />);
    expect(await screen.findByText(/inconclusive/)).toBeInTheDocument();
  });
});
