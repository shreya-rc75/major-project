"""Train the patient risk model (current + projected future risk) on the UCI
"Cervical cancer (Risk Factors)" dataset and export it as a small JSON file the
backend can load without pickles.

Usage (from repo root):  python ml/risk/train_risk.py
Outputs: backend/app/ai/risk_model.json, ml/risk/reports/*.json|png

Target: positive biopsy. Screening test results (Hinselmann, Schiller, Citology) and
the overall diagnosis columns (Dx, Dx:Cancer) are EXCLUDED: they are outcomes or tests,
not risk factors, and would leak the answer.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from sklearn.ensemble import HistGradientBoostingClassifier  # noqa: E402
from sklearn.linear_model import LogisticRegression  # noqa: E402
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score, roc_curve  # noqa: E402
from sklearn.model_selection import RepeatedStratifiedKFold  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
DATA = ROOT / "ml/risk/data/risk_factors_cervical_cancer.csv"
OUT_MODEL = ROOT / "backend/app/ai/risk_model.json"
OUT_REPORTS = ROOT / "ml/risk/reports"
VERSION = "1.0.0"

# (api name, source column(s), kind, transform, label shown in UI)
FEATURES = [
    ("age", "Age", "number", "none", "Age"),
    ("sexual_partners", "Number of sexual partners", "number", "log1p", "Number of sexual partners"),
    ("first_intercourse_age", "First sexual intercourse", "number", "none", "Age at first intercourse"),
    ("pregnancies", "Num of pregnancies", "number", "none", "Number of pregnancies"),
    ("smokes", "Smokes", "binary", "none", "Smoker (ever)"),
    ("smoking_years", "Smokes (years)", "number", "log1p", "Years of smoking"),
    ("packs_per_year", "Smokes (packs/year)", "number", "log1p", "Packs per year"),
    ("hormonal_contraceptives", "Hormonal Contraceptives", "binary", "none", "Hormonal contraceptives"),
    ("hormonal_contraceptive_years", "Hormonal Contraceptives (years)", "number", "log1p", "Years on hormonal contraceptives"),
    ("iud", "IUD", "binary", "none", "IUD"),
    ("iud_years", "IUD (years)", "number", "log1p", "Years with IUD"),
    ("std_history", "STDs", "binary", "none", "History of STDs"),
    ("std_count", "STDs (number)", "number", "log1p", "Number of STDs"),
    ("hpv_history", ["Dx:HPV", "STDs:HPV"], "binary", "none", "Previous HPV diagnosis"),
    ("cin_history", "Dx:CIN", "binary", "none", "Previous CIN diagnosis"),
]
TARGET = "Biopsy"

# +1: risk can only rise with the value, -1: only fall, 0: unconstrained (learned freely).
MONOTONIC = {
    "age": 0,                         # non-linear in reality (peaks mid-life); left free
    "sexual_partners": 1,
    "first_intercourse_age": -1,      # earlier sexual debut -> higher risk
    "pregnancies": 1,                 # multiparity
    "smokes": 1, "smoking_years": 1, "packs_per_year": 1,
    "hormonal_contraceptives": 1, "hormonal_contraceptive_years": 1,  # long-term use
    "iud": 0, "iud_years": 0,         # evidence suggests IUD may be protective; left free
    "std_history": 1, "std_count": 1, "hpv_history": 1, "cin_history": 1,
}


def load(path: Path) -> tuple[pd.DataFrame, pd.Series]:
    raw = pd.read_csv(path, na_values="?")
    X = pd.DataFrame()
    for name, src, *_ in FEATURES:
        X[name] = raw[src].max(axis=1) if isinstance(src, list) else raw[src]
    return X.astype(float), raw[TARGET].astype(int)


def fit_preprocessor(X: pd.DataFrame) -> dict:
    """Median imputation, log1p for skewed counts, standardisation (fitted on train only)."""
    pre = {}
    for name, _, kind, transform, _ in FEATURES:
        median = float(X[name].median())
        col = X[name].fillna(median)
        if transform == "log1p":
            col = np.log1p(col.clip(lower=0))
        pre[name] = {"median": median, "mean": float(col.mean()), "std": float(col.std() or 1.0),
                     "transform": transform, "kind": kind}
    return pre


def transform(X: pd.DataFrame, pre: dict) -> np.ndarray:
    cols = []
    for name, *_ in FEATURES:
        p = pre[name]
        col = X[name].fillna(p["median"])
        if p["transform"] == "log1p":
            col = np.log1p(col.clip(lower=0))
        cols.append((col - p["mean"]) / p["std"])
    return np.column_stack(cols)


def bootstrap_ci(y, p, fn, n=1000, seed=0):
    rng = np.random.default_rng(seed)
    vals = []
    for _ in range(n):
        idx = rng.integers(0, len(y), len(y))
        if y[idx].min() == y[idx].max():
            continue
        vals.append(fn(y[idx], p[idx]))
    return [round(float(np.percentile(vals, 2.5)), 3), round(float(np.percentile(vals, 97.5)), 3)]


def cross_validate(X, y, make_model, use_pre=True, seed=42):
    """Out-of-fold predictions averaged over 5 repeats of stratified 5-fold CV."""
    cv = RepeatedStratifiedKFold(n_splits=5, n_repeats=5, random_state=seed)
    oof_sum, oof_n = np.zeros(len(y)), np.zeros(len(y))
    fold_auc, fold_ap = [], []
    for tr, te in cv.split(X, y):
        model = make_model()
        if use_pre:
            pre = fit_preprocessor(X.iloc[tr])
            model.fit(transform(X.iloc[tr], pre), y.iloc[tr])
            p = model.predict_proba(transform(X.iloc[te], pre))[:, 1]
        else:
            model.fit(X.iloc[tr], y.iloc[tr])
            p = model.predict_proba(X.iloc[te])[:, 1]
        oof_sum[te] += p
        oof_n[te] += 1
        fold_auc.append(roc_auc_score(y.iloc[te], p))
        fold_ap.append(average_precision_score(y.iloc[te], p))
    return oof_sum / oof_n, np.array(fold_auc), np.array(fold_ap)


def threshold_stats(y, p, thr):
    pred = p >= thr
    tp, fn = int((pred & (y == 1)).sum()), int((~pred & (y == 1)).sum())
    tn, fp = int((~pred & (y == 0)).sum()), int((pred & (y == 0)).sum())
    return {"threshold": thr, "sensitivity": round(tp / (tp + fn), 3), "specificity": round(tn / (tn + fp), 3),
            "flagged_fraction": round(float(pred.mean()), 3), "tp": tp, "fn": fn, "tn": tn, "fp": fp}


def export_additive(model, X: pd.DataFrame) -> tuple[dict, float]:
    """Recover each factor's effect curve from an additive (stumps) model.

    Every tree splits on one feature, so log-odds(x) = c + sum_j g_j(x_j). We evaluate g_j at every
    observed value (and at "missing"), then centre each curve on its data average so that
    effect_j(x_j) is exactly that factor's SHAP value (interventional, data background).
    """
    ref = X.median().to_dict()
    ref_raw = float(model.decision_function(pd.DataFrame([ref]))[0])
    shapes, centred_sum = {}, 0.0
    for name, *_ in FEATURES:
        xs = np.sort(X[name].dropna().unique())
        grid = pd.DataFrame([ref] * (len(xs) + 1))
        grid[name] = list(xs) + [np.nan]
        g = model.decision_function(grid) - ref_raw  # g_j(v) - g_j(ref_j)
        g_vals, g_nan = g[:-1], float(g[-1])
        # data-average of g_j (including missing rows) for centring
        col = X[name]
        avg = float(np.mean([g_nan if np.isnan(v) else g_vals[np.searchsorted(xs, v)] for v in col]))
        shapes[name] = {"x": [float(v) for v in xs], "effect": [float(v - avg) for v in g_vals],
                        "effect_missing": g_nan - avg, "median": float(col.median())}
        centred_sum += avg
    base = ref_raw + centred_sum  # = mean log-odds over the training data
    return shapes, float(base)


def effect_at(shape: dict, value) -> float:
    """Step function: effect of the nearest observed value (splits sit between observed values)."""
    if value is None or (isinstance(value, float) and np.isnan(value)):
        return shape["effect_missing"]
    xs = shape["x"]
    i = int(np.searchsorted(xs, value))
    if i == 0:
        return shape["effect"][0]
    if i >= len(xs):
        return shape["effect"][-1]
    lo, hi = xs[i - 1], xs[i]
    return shape["effect"][i - 1] if value < (lo + hi) / 2 else shape["effect"][i]


def predict_raw_from_shapes(row: dict, shapes: dict, base: float) -> float:
    return base + sum(effect_at(shapes[k], row.get(k)) for k in shapes)


def main(argv=None) -> dict:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=str(DATA))
    ap.add_argument("--out-model", default=str(OUT_MODEL))
    ap.add_argument("--reports", default=str(OUT_REPORTS))
    args = ap.parse_args(argv)

    X, y = load(Path(args.data))
    yv = y.to_numpy()
    reports = Path(args.reports)
    reports.mkdir(parents=True, exist_ok=True)
    prevalence = float(yv.mean())

    def stumps():
        # One split per tree => additive model: risk = base + sum of per-factor effects (exact SHAP).
        # Monotonic constraints encode established epidemiology so that small-sample noise cannot make
        # longer exposure *lower* risk (which would make future-risk projections nonsensical).
        return HistGradientBoostingClassifier(max_leaf_nodes=2, learning_rate=0.05, max_iter=200,
                                              l2_regularization=1.0, random_state=0,
                                              monotonic_cst=[MONOTONIC[f[0]] for f in FEATURES])

    candidates = {
        "logistic_regression": (lambda: LogisticRegression(C=0.3, max_iter=2000), True),
        "gradient_boosting_depth3": (lambda: HistGradientBoostingClassifier(
            max_depth=3, learning_rate=0.05, max_iter=200, l2_regularization=1.0, random_state=0), False),
        "additive_boosted_stumps": (stumps, False),
    }
    comparison, oof = {}, {}
    for name, (make, use_pre) in candidates.items():
        p, aucs, aps = cross_validate(X, y, make, use_pre)
        oof[name] = p
        comparison[name] = {
            "roc_auc": round(float(roc_auc_score(yv, p)), 3),
            "roc_auc_95ci": bootstrap_ci(yv, p, roc_auc_score),
            "pr_auc": round(float(average_precision_score(yv, p)), 3),
            "pr_auc_95ci": bootstrap_ci(yv, p, average_precision_score),
            "brier": round(float(brier_score_loss(yv, p)), 4),
            "fold_roc_auc_mean_sd": [round(float(aucs.mean()), 3), round(float(aucs.std()), 3)],
        }
        print(name, comparison[name])

    # Deployed: additive boosted stumps. Discrimination close to deeper trees (and better than
    # logistic regression, whose CI includes chance), with exact per-factor SHAP values and a
    # pickle-free JSON export.
    chosen = "additive_boosted_stumps"
    p = oof[chosen]
    thresholds = {"moderate": 0.05, "high": 0.15}
    model = stumps().fit(X, y)
    shapes, base = export_additive(model, X)

    # The exported lookup tables must reproduce the sklearn model exactly.
    exported_raw = np.array([predict_raw_from_shapes(row, shapes, base) for row in X.to_dict("records")])
    max_diff = float(np.abs(exported_raw - model.decision_function(X)).max())
    assert max_diff < 1e-6, f"Exported model differs from sklearn by {max_diff}"

    bins = pd.qcut(p, 5, duplicates="drop")
    calib = pd.DataFrame({"p": p, "y": yv, "bin": bins}).groupby("bin", observed=True).agg(
        mean_predicted=("p", "mean"), observed=("y", "mean"), n=("y", "size"))

    metrics = {
        "dataset": {"name": "UCI Cervical cancer (Risk Factors)", "patients": int(len(y)), "positives": int(yv.sum()),
                    "prevalence": round(prevalence, 4),
                    "sha256": hashlib.sha256(Path(args.data).read_bytes()).hexdigest()},
        "validation": "5 x repeated stratified 5-fold cross-validation (out-of-fold), bootstrap 95% CI",
        "model_comparison": comparison,
        "chosen_model": chosen,
        "pr_auc_no_skill_baseline": round(prevalence, 3),
        "operating_points": [threshold_stats(yv, p, t) for t in (thresholds["moderate"], thresholds["high"])],
        "calibration_quintiles": [{k: (round(float(v), 4) if k != "n" else int(v)) for k, v in r.items()}
                                  for r in calib.to_dict("records")],
        "export_max_abs_difference": max_diff,
    }
    (reports / "risk_metrics.json").write_text(json.dumps(metrics, indent=2))

    fig, ax = plt.subplots(1, 2, figsize=(9, 4))
    for name, pp in oof.items():
        fpr, tpr, _ = roc_curve(yv, pp)
        ax[0].plot(fpr, tpr, label=f"{name} (AUC {roc_auc_score(yv, pp):.2f})")
    ax[0].plot([0, 1], [0, 1], "--", color="gray")
    ax[0].set(xlabel="False positive rate", ylabel="True positive rate", title="ROC (out-of-fold)")
    ax[0].legend(fontsize=7)
    lim = float(max(calib.mean_predicted.max(), calib.observed.max()) * 1.1)
    ax[1].plot([0, lim], [0, lim], "--", color="gray")
    ax[1].plot(calib.mean_predicted, calib.observed, "o-")
    ax[1].set(xlabel="Mean predicted risk", ylabel="Observed positive biopsy rate", title="Calibration (quintiles)")
    fig.tight_layout()
    fig.savefig(reports / "risk_roc_calibration.png", dpi=150)
    plt.close(fig)

    labels = {f[0]: f[4] for f in FEATURES}
    fig, axes = plt.subplots(3, 5, figsize=(15, 8))
    for axx, (name, sh) in zip(axes.flat, shapes.items(), strict=False):
        axx.step(sh["x"], sh["effect"], where="mid")
        axx.axhline(0, color="gray", lw=0.5)
        axx.set_title(labels[name], fontsize=9)
    fig.suptitle("Effect of each factor on risk (log-odds, relative to the average patient)")
    fig.tight_layout()
    fig.savefig(reports / "risk_factor_effects.png", dpi=130)
    plt.close(fig)

    exported = {
        "name": "nextcervical-risk-additive-gbm",
        "version": VERSION,
        "trained_at": datetime.now(timezone.utc).isoformat(),
        "target": "positive cervical biopsy",
        "model_type": "additive boosted stumps (log-odds = base + sum of per-factor effects)",
        "monotonic_constraints": MONOTONIC,
        "base_log_odds": base,
        "features": [
            {"name": name, "label": label, "kind": kind, **shapes[name]}
            for (name, _src, kind, _t, label) in FEATURES
        ],
        "thresholds": thresholds,
        "prevalence": prevalence,
        "metrics_summary": {
            "roc_auc": comparison[chosen]["roc_auc"], "roc_auc_95ci": comparison[chosen]["roc_auc_95ci"],
            "pr_auc": comparison[chosen]["pr_auc"], "pr_auc_95ci": comparison[chosen]["pr_auc_95ci"],
            "brier": comparison[chosen]["brier"], "validation": metrics["validation"],
            "sensitivity_at_moderate": metrics["operating_points"][0]["sensitivity"],
            "specificity_at_moderate": metrics["operating_points"][0]["specificity"],
        },
        "dataset_sha256": metrics["dataset"]["sha256"],
    }
    Path(args.out_model).write_text(json.dumps(exported, indent=2))
    print(json.dumps({k: metrics[k] for k in ("chosen_model", "operating_points")}, indent=2))
    print("Average absolute effect per factor:",
          {f["name"]: round(float(np.mean(np.abs(f["effect"]))), 3) for f in exported["features"]})
    return metrics


if __name__ == "__main__":
    main()
