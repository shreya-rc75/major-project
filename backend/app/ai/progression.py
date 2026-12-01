"""Future stage prediction: where an untreated lesion is likely to be in 1, 3, 5 and 10 years.

A 4-state yearly Markov model (NILM, LSIL, HSIL, SCC) fitted to published natural-history outcomes
(ml/progression/fit_progression.py). The start state comes from the image analysis; the patient's
risk-factor score scales the progression (worsening) transitions up or down.
"""

from __future__ import annotations

import json
from functools import lru_cache
from pathlib import Path

import numpy as np

MODEL_FILE = Path(__file__).with_name("progression_model.json")
STATES = ["NILM", "LSIL", "HSIL", "SCC"]
HORIZONS = (1, 3, 5, 10)

# Bethesda results that are not one of the four states: what the underlying lesion usually turns out to be.
# ASC-US: CIN2+ in roughly 5-10%; ASC-H: CIN2+ in roughly 30-40% (ASCCP risk tables).
START_MIX = {
    "NILM": {"NILM": 1.0},
    "ASCUS": {"NILM": 0.6, "LSIL": 0.32, "HSIL": 0.08},
    "LSIL": {"LSIL": 1.0},
    "ASCH": {"NILM": 0.35, "LSIL": 0.25, "HSIL": 0.40},
    "HSIL": {"HSIL": 1.0},
    "SCC": {"SCC": 1.0},
}
GRADE_TO_STAGE = {"normal": "NILM", "low_grade": "LSIL", "high_grade": "HSIL"}


@lru_cache(maxsize=1)
def load_model() -> dict:
    return json.loads(MODEL_FILE.read_text())


def risk_multiplier(risk_probability: float | None) -> float:
    """Patient risk relative to the risk model's base rate, clamped: >1 speeds progression."""
    m = load_model()
    if risk_probability is None:
        return 1.0
    lo, hi = m["risk_multiplier_bounds"]
    return float(np.clip(risk_probability / m["baseline_risk_probability"], lo, hi))


def annual_matrix(multiplier: float = 1.0) -> np.ndarray:
    """Scale every worsening transition (above the diagonal) and renormalise each row on the diagonal."""
    p = np.array(load_model()["annual_transition"], dtype=float)
    up = np.triu(p, k=1) * multiplier
    down = np.tril(p, k=-1)
    q = up + down
    for i in range(len(STATES)):
        excess = max(0.0, q[i].sum() - 0.999) if i < len(STATES) - 1 else 0.0
        if excess:  # very high multipliers: take the excess from the worsening transitions
            q[i, i + 1:] *= (q[i, i + 1:].sum() - excess) / q[i, i + 1:].sum()
        q[i, i] = 1.0 - q[i].sum() + q[i, i]
    return q


def start_distribution(stage: str | None, label: str | None = None) -> dict[str, float]:
    if stage in START_MIX:
        mix = START_MIX[stage]
    elif label in GRADE_TO_STAGE:
        mix = START_MIX[GRADE_TO_STAGE[label]]
    else:
        raise ValueError("A detected stage (NILM, ASCUS, LSIL, ASCH, HSIL or SCC) is needed")
    return {s: float(mix.get(s, 0.0)) for s in STATES}


def project(stage: str | None, label: str | None = None, risk_probability: float | None = None,
            horizons: tuple[int, ...] = HORIZONS) -> dict:
    start = start_distribution(stage, label)
    mult = risk_multiplier(risk_probability)
    p = annual_matrix(mult)
    v0 = np.array([start[s] for s in STATES])
    rows = []
    for years in horizons:
        v = v0 @ np.linalg.matrix_power(p, years)
        probs = {s: round(float(x), 4) for s, x in zip(STATES, v, strict=True)}
        rows.append({
            "years": years,
            "probabilities": probs,
            "most_likely": max(probs, key=probs.get),
            "hsil_or_worse": round(probs["HSIL"] + probs["SCC"], 4),
            "cancer": probs["SCC"],
        })
    if mult > 1.05:
        effect = f"Risk factors speed up progression ({mult:.1f}x the average rate)."
    elif mult < 0.95:
        effect = f"Risk factors slow progression ({mult:.1f}x the average rate)."
    else:
        effect = "Average progression rate (no risk-factor adjustment)." if risk_probability is None \
            else "Risk factors are close to average."
    return {
        "start_stage": stage or GRADE_TO_STAGE.get(label or "", "NILM"),
        "start_distribution": {s: round(v, 4) for s, v in start.items()},
        "risk_probability": risk_probability,
        "risk_multiplier": round(mult, 3),
        "risk_effect": effect,
        "horizons": rows,
        "assumes": "No treatment and no further screening. Rates fitted to published natural-history data "
                   "(Östör 1993). Estimates support, not replace, clinical follow-up decisions.",
    }
