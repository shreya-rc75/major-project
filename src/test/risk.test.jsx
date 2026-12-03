import { describe, expect, it } from "vitest";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { RiskForm, RiskResult } from "../components/risk/RiskPanel.jsx";
import { mockFetch } from "./helpers.js";

const RESULT = {
  probability: 0.21, category: "high", baseline_probability: 0.05,
  projections: [{ years: 5, probability: 0.24, category: "high" }, { years: 10, probability: 0.3, category: "high" }],
  contributions: [
    { name: "hormonal_contraceptive_years", label: "Years on hormonal contraceptives", value: 12, effect: 1.2 },
    { name: "first_intercourse_age", label: "Age at first intercourse", value: 22, effect: -0.27 },
    { name: "iud", label: "IUD", value: 0, effect: 0 },
  ],
  warnings: ["HPV is the main known cause of cervical cancer, but ..."],
  thresholds: { moderate: 0.05, high: 0.15 },
  model: { name: "m", version: "1.0.0", roc_auc: 0.62, roc_auc_95ci: [0.55, 0.69], validation: "CV" },
  disclaimer: "Statistical estimate.",
};

describe("risk prediction UI", () => {
  it("shows current and future risk, drivers and warnings", () => {
    render(<RiskResult result={RESULT} />);
    expect(screen.getAllByText("21%").length).toBeGreaterThan(0);
    expect(screen.getByRole("img", { name: /Now: 21%.*In 5 years: 24%.*In 10 years: 30%/ })).toBeInTheDocument();
    expect(screen.getByText("raises")).toBeInTheDocument();
    expect(screen.getByText("lowers")).toBeInTheDocument();
    expect(screen.queryByText(/^IUD/)).not.toBeInTheDocument(); // zero-effect factors hidden
    expect(screen.getByText(/HPV is the main known cause/)).toBeInTheDocument();
  });

  it("prefills from the patient and sends 0 years when the parent answer is No", async () => {
    const { calls } = mockFetch({ "POST /api/patients/7/risk-assessments": () => [201, { id: 1 }] });
    let done = false;
    render(
      <MemoryRouter>
        <RiskForm patient={{ id: 7, date_of_birth: "1980-01-15", hpv_status: "positive" }}
          onDone={() => { done = true; }} onCancel={() => {}} />
      </MemoryRouter>
    );
    expect(Number(screen.getByLabelText("Age (years) *").value)).toBeGreaterThan(40);
    expect(screen.getByLabelText("Previous HPV diagnosis / HPV positive").value).toBe("1");
    await userEvent.selectOptions(screen.getByLabelText("Smoker (ever)", { exact: true }), "0");
    expect(screen.getByLabelText("Years of smoking")).toBeDisabled();
    await userEvent.click(screen.getByRole("button", { name: "Calculate risk" }));
    const body = calls.find((c) => c.key === "POST /api/patients/7/risk-assessments").body;
    expect(body).toMatchObject({ smokes: 0, smoking_years: 0, packs_per_year: 0, hpv_history: 1 });
    expect(body.iud).toBeUndefined(); // unknown stays unknown
    expect(done).toBe(true);
  });

  it("quick check estimates without saving to a patient", async () => {
    const { calls } = mockFetch({ "POST /api/predict-risk": () => [200, RESULT] });
    let got = null;
    render(<MemoryRouter><RiskForm predictOnly submitLabel="Estimate risk" onDone={(r) => { got = r; }} /></MemoryRouter>);
    expect(screen.queryByRole("button", { name: "Cancel" })).not.toBeInTheDocument();
    await userEvent.type(screen.getByLabelText("Age (years) *"), "34");
    await userEvent.click(screen.getByRole("button", { name: "Estimate risk" }));
    expect(calls.map((c) => c.key)).toEqual(["POST /api/predict-risk"]);
    expect(got.result.probability).toBe(0.21);
  });
});
