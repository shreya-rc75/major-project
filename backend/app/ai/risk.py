"""Patient risk model: current and projected (future) risk from clinical risk factors.

The model is an additive gradient-boosted model exported to JSON by ml/risk/train_risk.py:
    log-odds = base + sum_j effect_j(x_j)
Each effect_j(x_j) is exactly factor j's SHAP value, so explanations are exact.
No pickles and no ML libraries are needed at runtime.
"""

from __future__ import annotations

import bisect
import json
import math
from functools import lru_cache
from pathlib import Path

MODEL_FILE = Path(__file__).with_name("risk_model.json")
PROJECTION_YEARS = (5, 10)

RISK_DISCLAIMER = (
    "Statistical estimate from a model trained on a public dataset (858 patients, 55 positive biopsies). "
    "It does not replace HPV testing, cytology or clinical judgement."
)


@lru_cache(maxsize=1)
def load_model(path: str | None = None) -> dict:
    model = json.loads(Path(path or MODEL_FILE).read_text())
    model["_by_name"] = {f["name"]: f for f in model["features"]}
    return model


def _effect(feature: dict, value) -> float:
    if value is None:
        return feature["effect_missing"]
    xs = feature["x"]
    i = bisect.bisect_left(xs, value)
    if i == 0:
        return feature["effect"][0]
    if i >= len(xs):
        return feature["effect"][-1]
    return feature["effect"][i - 1] if value < (xs[i - 1] + xs[i]) / 2 else feature["effect"][i]


def _sigmoid(z: float) -> float:
    return 1 / (1 + math.exp(-z))


def category(probability: float, model: dict | None = None) -> str:
    t = (model or load_model())["thresholds"]
    if probability >= t["high"]:
        return "high"
    if probability >= t["moderate"]:
        return "moderate"
    return "low"


def score(inputs: dict, model: dict | None = None) -> dict:
    model = model or load_model()
    contributions = []
    z = model["base_log_odds"]
    for f in model["features"]:
        value = inputs.get(f["name"])
        eff = _effect(f, value)
        z += eff
        contributions.append({"name": f["name"], "label": f["label"], "value": value, "effect": round(eff, 4)})
    p = _sigmoid(z)
    contributions.sort(key=lambda c: -abs(c["effect"]))
    return {"probability": p, "category": category(p, model), "log_odds": z, "contributions": contributions}


def project(inputs: dict, years: int) -> dict:
    """Same patient `years` from now if current exposures continue (age and exposure durations grow)."""
    future = dict(inputs)
    if future.get("age") is not None:
        future["age"] = future["age"] + years
    for flag, duration in (("hormonal_contraceptives", "hormonal_contraceptive_years"),
                           ("iud", "iud_years"), ("smokes", "smoking_years")):
        if future.get(flag) == 1:
            future[duration] = (future.get(duration) or 0) + years
    return future


def assess(inputs: dict) -> dict:
    model = load_model()
    current = score(inputs, model)
    projections = []
    for years in PROJECTION_YEARS:
        s = score(project(inputs, years), model)
        projections.append({"years": years, "probability": round(s["probability"], 4), "category": s["category"]})

    warnings = []
    if inputs.get("hpv_history") == 1:
        warnings.append("HPV is the main known cause of cervical cancer, but the training data had too few HPV cases "
                        "(18) for the model to learn its effect. Follow HPV-positive management guidelines regardless "
                        "of this score.")
    if inputs.get("cin_history") == 1:
        warnings.append("Previous CIN diagnosis: follow-up should follow CIN surveillance guidelines regardless of "
                        "this score.")
    age = inputs.get("age")
    if age is not None and not (13 <= age <= 84):
        warnings.append("Age is outside the range seen in training (13–84); the estimate is less reliable.")
    missing = [c["label"] for c in current["contributions"] if c["value"] is None]
    if missing:
        warnings.append(f"Not provided (population median assumed): {', '.join(missing)}.")

    return {
        "probability": round(current["probability"], 4),
        "category": current["category"],
        "baseline_probability": round(_sigmoid(model["base_log_odds"]), 4),
        "contributions": current["contributions"],
        "projections": projections,
        "warnings": warnings,
        "thresholds": model["thresholds"],
        "model": {"name": model["name"], "version": model["version"], **model["metrics_summary"]},
        "disclaimer": RISK_DISCLAIMER,
    }


def model_info() -> dict:
    model = load_model()
    return {
        "name": model["name"],
        "version": model["version"],
        "target": model["target"],
        "thresholds": model["thresholds"],
        "metrics": model["metrics_summary"],
        "prevalence": model["prevalence"],
        "features": [{"name": f["name"], "label": f["label"], "kind": f["kind"], "median": f["median"],
                      "min": f["x"][0], "max": f["x"][-1]} for f in model["features"]],
        "disclaimer": RISK_DISCLAIMER,
    }
