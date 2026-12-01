"""Fit the yearly stage-transition matrix used for CerviNexa's future-stage prediction.

States: NILM (normal), LSIL (~CIN1), HSIL (~CIN2/3), SCC (invasive cancer, absorbing).

Calibration targets are the untreated outcomes in Östör AG, "Natural history of cervical intraepithelial
neoplasia: a critical review", Int J Gynecol Pathol 1993;12:186-192:
  CIN1: 57% regress, 32% persist, 11% progress to CIN3, 1% to invasion
  CIN2: 43% regress, 35% persist, 22% to CIN3, 5% to invasion; CIN3: 33% regress, >12% to invasion
We treat them as 5-year outcomes (cohort follow-up was typically several years; a prospective cohort
found ~20% of CIN2 reaching CIN3 within 5 years). HSIL targets average the CIN2 and CIN3 figures.
New lesions in a normal cervix: 2%/year to LSIL and 0.2%/year to HSIL (population-level assumption).

Run:  python ml/progression/fit_progression.py   -> backend/app/ai/progression_model.json
"""

import json
from pathlib import Path

import numpy as np
from scipy.optimize import least_squares

STATES = ["NILM", "LSIL", "HSIL", "SCC"]
YEARS = 5
NILM_TO_LSIL, NILM_TO_HSIL = 0.02, 0.002
TARGETS = {  # 5-year outcome distribution starting from each lesion
    "LSIL": [0.57, 0.31, 0.11, 0.01],
    "HSIL": [0.30, 0.08, 0.53, 0.09],
}


def matrix(theta) -> np.ndarray:
    r1, p1, p1s, r2, r3, p2 = theta
    return np.array([
        [1 - NILM_TO_LSIL - NILM_TO_HSIL, NILM_TO_LSIL, NILM_TO_HSIL, 0.0],
        [r1, 1 - r1 - p1 - p1s, p1, p1s],
        [r2, r3, 1 - r2 - r3 - p2, p2],
        [0.0, 0.0, 0.0, 1.0],
    ])


def residuals(theta):
    pk = np.linalg.matrix_power(matrix(theta), YEARS)
    return np.concatenate([pk[STATES.index(s)] - np.array(t) for s, t in TARGETS.items()])


def main():
    fit = least_squares(residuals, x0=[0.15, 0.03, 0.002, 0.1, 0.02, 0.02],
                        bounds=([0] * 6, [0.6, 0.3, 0.05, 0.5, 0.3, 0.2]))
    p = matrix(fit.x)
    p5 = np.linalg.matrix_power(p, YEARS)
    out = {
        "states": STATES,
        "annual_transition": np.round(p, 5).tolist(),
        "calibration": {
            "source": "Östör AG. Natural history of cervical intraepithelial neoplasia: a critical review. "
                      "Int J Gynecol Pathol. 1993;12(2):186-192.",
            "assumed_horizon_years": YEARS,
            "targets_5y": TARGETS,
            "fitted_5y": {s: np.round(p5[STATES.index(s)], 3).tolist() for s in TARGETS},
            "max_abs_error": round(float(np.abs(fit.fun).max()), 4),
        },
        "baseline_risk_probability": round(55 / 858, 4),  # biopsy-positive rate in the risk model's data
        "risk_multiplier_bounds": [0.5, 3.0],
    }
    dest = Path(__file__).resolve().parents[2] / "backend/app/ai/progression_model.json"
    dest.write_text(json.dumps(out, indent=2) + "\n")
    print(json.dumps(out, indent=2))


if __name__ == "__main__":
    main()
